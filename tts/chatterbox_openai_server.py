#!/usr/bin/env python3
"""OpenAI-compatible speech server for Chatterbox Turbo.

The open weights include one built-in speaker (conds.pt). "stewie" clones the
local demo clip. "clone" uses the request's reference WAV.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from pasteit.tts_lane import (  # noqa: E402
    GPU_BREATHER_SECONDS,
    MIN_RAM_TO_LOAD,
    MIN_RAM_TO_SPEAK,
    Overloaded,
    SpeechTurn,
    assert_host_ram,
    assert_vram,
    call_with_deadline,
    claim_tts,
    exit_if_stuck,
    install_cuda_guard,
    release_cuda,
    speak_deadline,
)

log = logging.getLogger("chatterbox")
MAX_CHARS = 1200
DEFAULT_VOICE = "builtin"


class EngineState:
    def __init__(self):
        self.status = "loading"
        self.error = ""
        self.device = ""
        self.sample_rate = 24000
        self.model = None
        self.builtin_conds = None
        self.turn = SpeechTurn(log)

    def load(self) -> None:
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True,max_split_size_mb:128")
        try:
            # Turbo is the heavy model. The seat stays with this process
            # until the runner unloads it or the deadline kills a stuck call.
            claim_tts("chatterbox")
            assert_host_ram(MIN_RAM_TO_LOAD)
            import torch

            # PASTEIT_DEVICE=cpu forces CPU (slow but works on sm_120 cards
            # whose torch build has no kernel image). Default stays cuda.
            force_cpu = os.environ.get("PASTEIT_DEVICE", "").strip().lower() == "cpu"
            use_cuda = torch.cuda.is_available() and not force_cpu
            if use_cuda:
                try:
                    install_cuda_guard(torch)
                    assert_vram(torch)
                    self.device = torch.cuda.get_device_name(0)
                    log.info("CUDA device %s capability %s", self.device, torch.cuda.get_device_capability(0))
                    from chatterbox.tts_turbo import ChatterboxTurboTTS

                    try:
                        model = ChatterboxTurboTTS.from_pretrained(device="cuda")
                    except RuntimeError as exc:
                        # sm_120 (RTX 5060 Ti) vs cu124 torch: no kernel
                        # image. Fall back to CPU instead of dying.
                        if "kernel image" not in str(exc).lower() and "sm_" not in str(exc).lower():
                            raise
                        log.warning("CUDA kernel missing (%s); falling back to CPU", exc)
                        use_cuda = False
                        model = ChatterboxTurboTTS.from_pretrained(device="cpu")
                        self.device = "cpu (fallback)"
                except RuntimeError:
                    raise
            else:
                reason = "PASTEIT_DEVICE=cpu" if force_cpu else "no CUDA"
                log.info("Chatterbox loading on CPU (%s)", reason)
                import perth as _perth

                if getattr(_perth, "PerthImplicitWatermarker", None) is None:
                    # perth install missing its torch net
                    # (setuptools/pkg_resources drift). Watermarking is
                    # optional tagging, so stub it and keep clones alive.
                    class _NoWatermark:
                        def __init__(self, *a, **k):
                            pass

                        def apply_watermark(self, wav, *a, **k):
                            return wav

                    _perth.PerthImplicitWatermarker = _NoWatermark  # type: ignore
                    log.warning("perth watermarker missing; using no-op stub")
                from chatterbox.tts_turbo import ChatterboxTurboTTS

                model = ChatterboxTurboTTS.from_pretrained(device="cpu")
                self.device = "cpu" 
            if model.conds is None:
                raise RuntimeError("Chatterbox Turbo loaded without its built-in voice (conds.pt).")
            self.model = model
            self.builtin_conds = model.conds
            self.sample_rate = int(model.sr)
            self.status = "ready"
            if use_cuda:
                free, total = torch.cuda.mem_get_info()
            if use_cuda:
                log.info(
                    "Chatterbox Turbo ready at %s Hz. GPU free %.1f GB of %.1f GB.",
                    self.sample_rate,
                    free / (1024**3),
                    total / (1024**3),
                )
            else:
                log.info("Chatterbox Turbo ready at %s Hz on %s.", self.sample_rate, self.device)
        except Exception as exc:
            self.status = "error"
            self.error = str(exc)
            log.exception("Chatterbox failed to load")

    def speak(self, text: str, voice: str, speed: float, reference: str) -> bytes:
        """One Chatterbox request.

        builtin uses the weights' conds.pt. stewie swaps in the demo
        clip. clone requires the caller's reference WAV.
        """
        if self.status == "loading":
            raise Busy("Chatterbox is still loading")
        if self.status != "ready" or self.model is None or self.builtin_conds is None:
            raise RuntimeError(self.error or "Chatterbox is not loaded")
        if len(text) > MAX_CHARS:
            raise ValueError(f"Send at most {MAX_CHARS} characters per request")
        voice = (voice or DEFAULT_VOICE).strip()
        if voice not in _voice_ids():
            raise ValueError(f"Unknown Chatterbox voice: {voice}")
        preset = _preset_wav(voice)
        if preset:
            reference = preset
        elif voice == "clone" and not reference:
            raise ValueError("Reference WAV voice needs a WAV longer than 5 seconds")
        elif voice != "clone":
            reference = ""
        log.info("Speaking with %s", voice)

        def _once() -> bytes:
            assert_host_ram(MIN_RAM_TO_SPEAK)
            import torch

            if self.device.startswith("cpu"):
                pass  # CPU fallback: no VRAM to assert
            else:
                assert_vram(torch)

            def work() -> bytes:
                with torch.inference_mode():
                    try:
                        if reference:
                            wav = self.model.generate(text, audio_prompt_path=reference)
                        else:
                            self.model.conds = self.builtin_conds
                            wav = self.model.generate(text)
                    except AssertionError as exc:
                        message = str(exc)
                        if "longer than 5" in message:
                            raise ValueError("Reference WAV needs to be longer than 5 seconds") from exc
                        raise
                    finally:
                        self.model.conds = self.builtin_conds
                samples = wav.squeeze().detach().float().cpu().numpy()
                from pasteit.audio import apply_speed, write_wav_bytes

                return apply_speed(write_wav_bytes(samples, self.sample_rate), speed)

            try:
                limit = speak_deadline(reference)
                return call_with_deadline(limit, work, lambda: exit_if_stuck(limit))
            finally:
                release_cuda()
                time.sleep(GPU_BREATHER_SECONDS)

        return self.turn.run(_once)


class Busy(RuntimeError):
    pass


class SpeechHandler(BaseHTTPRequestHandler):
    server_version = "PasteItChatterbox/0.1"

    def log_message(self, fmt: str, *args) -> None:
        if urlparse(self.path).path == "/health":
            return
        log.info("%s %s", self.address_string(), fmt % args)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        state: EngineState = self.server.state
        if path == "/health":
            self._json(
                200,
                {
                    "status": state.status,
                    "error": state.error,
                    "engine": "chatterbox",
                    "model": "ResembleAI/chatterbox-turbo",
                    "device": state.device,
                    "sample_rate": state.sample_rate,
                    "waiting": state.turn.waiting,
                },
            )
            return
        if path == "/v1/audio/voices":
            self._json(200, {"voices": _voice_catalog()})
            return
        if path == "/v1/models":
            self._json(
                200,
                {"object": "list", "data": [{"id": "ResembleAI/chatterbox-turbo", "object": "model"}]},
            )
            return
        self._json(404, {"error": {"message": "Not found"}})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path != "/v1/audio/speech":
            self._json(404, {"error": {"message": "Not found"}})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length > 100_000:
                raise ValueError("Request is too large")
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            text = str(payload.get("input") or "").strip()
            if not text:
                raise ValueError("input is required")
            voice = str(payload.get("voice") or DEFAULT_VOICE)
            speed = float(payload.get("speed") or 1)
            speed = min(2.0, max(0.5, speed))
            reference = ""
            if voice.strip() == "clone":
                reference = _reference_wav(str(payload.get("reference_wav_path") or ""))
            audio = self.server.state.speak(text, voice, speed, reference)
        except Busy as exc:
            self._json(503, {"error": {"message": str(exc)}})
            return
        except Overloaded as exc:
            self._json(429, {"error": {"message": str(exc)}})
            return
        except ValueError as exc:
            self._json(400, {"error": {"message": str(exc)}})
            return
        except Exception as exc:
            log.exception("Speech request failed")
            self._json(500, {"error": {"message": str(exc)}})
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Content-Length", str(len(audio)))
        self.end_headers()
        self.wfile.write(audio)

    def _json(self, code: int, payload: dict) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class SpeechServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve Chatterbox Turbo at /v1/audio/speech")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8093)
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        log.error("Refusing to listen on %s. Use 127.0.0.1.", args.host)
        return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    state = EngineState()
    threading.Thread(target=state.load, name="chatterbox-load", daemon=True).start()
    server = SpeechServer((args.host, args.port), SpeechHandler)
    server.state = state
    log.info("Chatterbox speech API at http://%s:%s/v1/audio/speech", args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


def _project_root() -> Path:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    return root


def _voice_ids() -> set[str]:
    _project_root()
    from pasteit.voice_catalog import list_chatterbox_voices

    return {row["id"] for row in list_chatterbox_voices()}


def _voice_catalog() -> list[dict[str, str]]:
    _project_root()
    from pasteit.voice_catalog import list_chatterbox_voices

    return list_chatterbox_voices()


def _preset_wav(voice: str) -> str:
    _project_root()
    from pasteit.voice_catalog import chatterbox_preset_wav

    path = chatterbox_preset_wav(voice)
    if path is None:
        return ""
    if not path.is_file():
        raise ValueError("Stewie reference WAV is missing")
    return str(path)


def _reference_wav(reference: str) -> str:
    if not reference:
        raise ValueError("Reference WAV voice needs a WAV longer than 5 seconds")
    ref_path = Path(reference).expanduser()
    if not ref_path.is_file() or ref_path.suffix.lower() != ".wav":
        raise ValueError("reference_wav_path needs to be a WAV file")
    if ref_path.stat().st_size > 15_000_000:
        raise ValueError("Reference audio is too large")
    return str(ref_path)


if __name__ == "__main__":
    sys.exit(main())
