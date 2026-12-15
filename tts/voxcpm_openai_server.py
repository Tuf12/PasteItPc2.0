#!/usr/bin/env python3
"""OpenAI-compatible speech server for VoxCPM2.

vLLM-Omni's published recipe asks for about 24 GB of GPU memory. This machine
has a 16 GB card, so this process loads the official VoxCPM library directly
and serves the same POST /v1/audio/speech shape.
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

log = logging.getLogger("voxcpm")
MAX_CHARS = 2500


class VoiceState:
    def __init__(self, model_id: str):
        self.model_id = model_id
        self.status = "loading"
        self.error = ""
        self.device = ""
        self.sample_rate = 48000
        self.model = None
        self.turn = SpeechTurn(log)

    def load(self) -> None:
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True,max_split_size_mb:128")
        try:
            # Same seat as Kokoro and Chatterbox. This process waits if
            # another speech server still holds the lock file.
            claim_tts("voxcpm2")
            assert_host_ram(MIN_RAM_TO_LOAD)
            import torch

            if not torch.cuda.is_available():
                raise RuntimeError("CUDA is not available in this Python. VoxCPM2 runs on the GPU.")
            install_cuda_guard(torch)
            assert_vram(torch)
            self.device = torch.cuda.get_device_name(0)
            log.info("CUDA device %s capability %s", self.device, torch.cuda.get_device_capability(0))
            from voxcpm import VoxCPM

            try:
                model = VoxCPM.from_pretrained(self.model_id, load_denoiser=False)
            except TypeError:
                model = VoxCPM.from_pretrained(self.model_id)
            self.model = model
            self.sample_rate = _sample_rate(model)
            self.status = "ready"
            free, total = torch.cuda.mem_get_info()
            log.info(
                "VoxCPM2 ready at %s Hz. GPU free %.1f GB of %.1f GB.",
                self.sample_rate,
                free / (1024**3),
                total / (1024**3),
            )
        except Exception as exc:
            self.status = "error"
            self.error = str(exc)
            log.exception("VoxCPM2 failed to load")

    def speak(self, text: str, instructions: str, speed: float, seed: int, reference: str) -> bytes:
        """One VoxCPM2 request. Instructions are prepended as a control phrase.

        Speed is applied after synthesis with atempo. The GPU cache is
        dropped after every call so the desktop can use the card.
        """
        if self.status == "loading":
            raise Busy("VoxCPM2 is still loading")
        if self.status != "ready" or self.model is None:
            raise RuntimeError(self.error or "VoxCPM2 is not loaded")
        spoken = _with_instructions(text, instructions)
        if len(spoken) > MAX_CHARS:
            raise ValueError(f"Send at most {MAX_CHARS} characters per request")

        def _once() -> bytes:
            assert_host_ram(MIN_RAM_TO_SPEAK)
            import torch

            assert_vram(torch)

            def work() -> bytes:
                with torch.inference_mode():
                    samples = _generate(self.model, spoken, seed, reference)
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
    server_version = "PasteItVoxCPM/0.1"

    def log_message(self, fmt: str, *args) -> None:
        if urlparse(self.path).path == "/health":
            return
        log.info("%s %s", self.address_string(), fmt % args)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        state: VoiceState = self.server.state
        if path == "/health":
            self._json(
                200,
                {
                    "status": state.status,
                    "error": state.error,
                    "model": state.model_id,
                    "device": state.device,
                    "sample_rate": state.sample_rate,
                    "waiting": state.turn.waiting,
                },
            )
            return
        if path == "/v1/models":
            self._json(200, {"object": "list", "data": [{"id": state.model_id, "object": "model"}]})
            return
        if path == "/v1/audio/voices":
            self._json(200, {"voices": []})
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
            instructions = str(payload.get("instructions") or "")
            speed = float(payload.get("speed") or 1)
            speed = min(2.0, max(0.5, speed))
            seed = int(payload.get("seed") or 42)
            reference = str(payload.get("reference_wav_path") or "")
            if reference:
                ref_path = Path(reference).expanduser()
                if not ref_path.is_file() or ref_path.suffix.lower() != ".wav":
                    raise ValueError("reference_wav_path needs to be a WAV file")
                if ref_path.stat().st_size > 15_000_000:
                    raise ValueError("Reference audio is too large")
                reference = str(ref_path)
            audio = self.server.state.speak(text, instructions, speed, seed, reference)
            response_format = str(payload.get("response_format") or "wav")
            if response_format == "mp3":
                audio = _to_mp3(audio)
                content_type = "audio/mpeg"
            else:
                content_type = "audio/wav"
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
        self.send_header("Content-Type", content_type)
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
    parser = argparse.ArgumentParser(description="Serve VoxCPM2 at /v1/audio/speech")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8091)
    parser.add_argument("--model", default="openbmb/VoxCPM2")
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        log.error("Refusing to listen on %s. Use 127.0.0.1.", args.host)
        return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    state = VoiceState(args.model)
    threading.Thread(target=state.load, name="voxcpm-load", daemon=True).start()
    server = SpeechServer((args.host, args.port), SpeechHandler)
    server.state = state
    log.info("VoxCPM2 speech API at http://%s:%s/v1/audio/speech", args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


def _with_instructions(text: str, instructions: str) -> str:
    description = instructions.strip().strip("()")
    if description and not text.startswith("("):
        return f"({description}){text}"
    return text


def _generate(model, text: str, seed: int, reference: str):
    import inspect

    target = getattr(model, "_generate", model.generate)
    try:
        parameters = inspect.signature(target).parameters
    except (TypeError, ValueError):
        parameters = {}
    accepts_any = any(item.kind == inspect.Parameter.VAR_KEYWORD for item in parameters.values())

    def allow(name: str) -> bool:
        return accepts_any or name in parameters

    kwargs = {"text": text}
    if allow("cfg_value"):
        kwargs["cfg_value"] = 2.0
    if allow("inference_timesteps"):
        kwargs["inference_timesteps"] = 10
    if allow("seed"):
        kwargs["seed"] = seed
    if reference and allow("reference_wav_path"):
        kwargs["reference_wav_path"] = reference
    wav = model.generate(**kwargs)
    if isinstance(wav, tuple):
        wav = wav[0]
    return wav


def _sample_rate(model) -> int:
    for obj in (model, getattr(model, "tts_model", None)):
        if obj is None:
            continue
        for name in ("sample_rate", "sr"):
            value = getattr(obj, name, None)
            if isinstance(value, int) and value > 1000:
                return value
    return 48000


def _to_mp3(wav_bytes: bytes) -> bytes:
    import shutil
    import subprocess
    import tempfile

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required to return mp3")
    with tempfile.TemporaryDirectory(prefix="pasteit-mp3-") as folder:
        source = Path(folder) / "in.wav"
        target = Path(folder) / "out.mp3"
        source.write_bytes(wav_bytes)
        result = subprocess.run(
            [ffmpeg, "-nostdin", "-y", "-i", str(source), "-c:a", "libmp3lame", "-q:a", "2", str(target)],
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode("utf-8", "replace")[-400:])
        return target.read_bytes()


if __name__ == "__main__":
    sys.exit(main())
