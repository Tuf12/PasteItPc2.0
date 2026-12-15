#!/usr/bin/env python3
"""OpenAI-compatible speech server for Kokoro-82M on CUDA."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from pasteit.tts_lane import (  # noqa: E402
    MIN_RAM_TO_LOAD,
    MIN_RAM_TO_SPEAK,
    SPEAK_DEADLINE_SECONDS,
    Overloaded,
    SpeechTurn,
    assert_host_ram,
    assert_vram,
    call_with_deadline,
    claim_tts,
    exit_if_stuck,
    install_cuda_guard,
)

log = logging.getLogger("kokoro")
MAX_CHARS = 2500
SAMPLE_RATE = 24000


class EngineState:
    def __init__(self):
        self.status = "loading"
        self.error = ""
        self.lock = threading.RLock()
        self.pipes: dict[str, object] = {}
        self.turn = SpeechTurn(log)
        self._cuda_ready = False

    def load(self) -> None:
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        os.environ.setdefault("OMP_NUM_THREADS", "4")
        try:
            # The lane lock is held for the life of this process. A second
            # model waits in the runner until this process exits.
            claim_tts("kokoro")
            assert_host_ram(MIN_RAM_TO_LOAD)
            from kokoro import KPipeline  # noqa: F401

            self.status = "ready"
            log.info("Kokoro ready for CUDA loads at %s Hz", SAMPLE_RATE)
        except Exception as exc:
            self.status = "error"
            self.error = str(exc)
            log.exception("Kokoro failed to load")

    def _prepare_cuda(self) -> None:
        import torch

        if not self._cuda_ready:
            if not torch.cuda.is_available():
                raise RuntimeError("CUDA is not available. Kokoro runs on the GPU.")
            install_cuda_guard(torch)
            self._cuda_ready = True
        assert_vram(torch)

    def pipeline_for(self, voice: str):
        from kokoro import KPipeline

        lang = "b" if voice.startswith("b") else "a"
        with self.lock:
            pipe = self.pipes.get(lang)
            if pipe is None:
                self._prepare_cuda()
                pipe = KPipeline(lang_code=lang, device="cuda")
                self.pipes[lang] = pipe
            return pipe

    def speak(self, text: str, voice: str, speed: float) -> bytes:
        """One Kokoro request. A pipeline is cached per language code.

        The 180 second watcher calls exit_if_stuck, which ends the
        process, because a stuck CUDA call cannot be cancelled.
        """
        if self.status == "loading":
            raise Busy("Kokoro is still loading")
        if self.status != "ready":
            raise RuntimeError(self.error or "Kokoro is not loaded")
        if len(text) > MAX_CHARS:
            raise ValueError(f"Send at most {MAX_CHARS} characters per request")
        import numpy as np

        voice = (voice or "af_bella").strip()
        if not _known_voice(voice):
            raise ValueError(f"Unknown Kokoro voice: {voice}")
        log.info("Speaking with %s", voice)
        speed = min(2.0, max(0.5, speed))

        def _once() -> bytes:
            assert_host_ram(MIN_RAM_TO_SPEAK)
            import torch

            assert_vram(torch)
            chunks = []

            def work() -> bytes:
                with self.lock:
                    for result in self.pipeline_for(voice)(text, voice=voice, speed=speed):
                        audio = result.audio
                        if audio is None:
                            continue
                        chunks.append(audio.detach().cpu().numpy().reshape(-1))
                if not chunks:
                    raise RuntimeError("Kokoro returned no audio")
                samples = np.clip(np.concatenate(chunks), -1, 1)
                pcm = (samples * 32767).astype(np.int16)
                return _wav_bytes(pcm.tobytes())

            return call_with_deadline(SPEAK_DEADLINE_SECONDS, work, exit_if_stuck)

        return self.turn.run(_once)


class Busy(RuntimeError):
    pass


class SpeechHandler(BaseHTTPRequestHandler):
    server_version = "PasteItKokoro/0.1"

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
                    "engine": "kokoro",
                    "sample_rate": SAMPLE_RATE,
                    "waiting": state.turn.waiting,
                },
            )
            return
        if path == "/v1/audio/voices":
            self._json(200, {"voices": _voice_catalog()})
            return
        if path == "/v1/models":
            self._json(200, {"object": "list", "data": [{"id": "hexgrad/Kokoro-82M", "object": "model"}]})
            return
        self._json(404, {"error": {"message": "Not found"}})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path != "/v1/audio/speech":
            self._json(404, {"error": {"message": "Not found"}})
            return
        try:
            length = int(self.headers.get("Content-Length", "0") or 0)
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            text = str(payload.get("input") or "").strip()
            if not text:
                raise ValueError("input is required")
            voice = str(payload.get("voice") or "af_bella")
            speed = float(payload.get("speed") or 1)
            audio = self.server.state.speak(text, voice, speed)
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
    parser = argparse.ArgumentParser(description="Serve Kokoro at /v1/audio/speech")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8092)
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        log.error("Refusing to listen on %s. Use 127.0.0.1.", args.host)
        return 1
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    state = EngineState()
    threading.Thread(target=state.load, name="kokoro-load", daemon=True).start()
    server = SpeechServer((args.host, args.port), SpeechHandler)
    server.state = state
    log.info("Kokoro speech API at http://%s:%s/v1/audio/speech", args.host, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()
    return 0


def _known_voice(voice: str) -> bool:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from pasteit.voice_catalog import KOKORO_VOICE_IDS

    return voice in KOKORO_VOICE_IDS


def _voice_catalog() -> list[dict[str, str]]:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from pasteit.voice_catalog import list_kokoro_voices

    return list_kokoro_voices()


def _wav_bytes(pcm: bytes) -> bytes:
    import io

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE)
        handle.writeframes(pcm)
    return buffer.getvalue()


if __name__ == "__main__":
    sys.exit(main())