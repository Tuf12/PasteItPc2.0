"""GPU seat checks. They do not start a speech process or bind a port."""

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

import anyio

from pasteit.api import create_app
from pasteit.errors import PasteItError
from pasteit.runner import IDLE_SECONDS, Runner
from pasteit.tts_lane import (
    GPU_MEMORY_FRACTION,
    MIN_FREE_VRAM_BYTES,
    MIN_RAM_TO_LOAD,
    REFERENCE_DEADLINE_SECONDS,
    SPEAK_DEADLINE_SECONDS,
    speak_deadline,
)


class FakeProc:
    def __init__(self, args):
        self.args = args
        self.pid = 4242
        self.returncode = None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = -15
        return self.returncode

    def terminate(self):
        self.returncode = -15

    def kill(self):
        self.returncode = -9


class RunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._lock_env = os.environ.get("PASTEIT_TTS_LOCK")
        os.environ["PASTEIT_TTS_LOCK"] = str(Path(self.tmp.name) / "tts.lane.lock")
        self.started: list[FakeProc] = []
        self.posts: list[tuple] = []
        self.timeouts: list[float] = []

    def tearDown(self):
        if self._lock_env is None:
            os.environ.pop("PASTEIT_TTS_LOCK", None)
        else:
            os.environ["PASTEIT_TTS_LOCK"] = self._lock_env
        self.tmp.cleanup()

    def _popen(self, args, **kwargs):
        proc = FakeProc(args)
        self.started.append(proc)
        return proc

    def _post(self, url, payload, timeout=40 * 60):
        self.posts.append((url, payload))
        self.timeouts.append(timeout)
        return b"RIFF"

    def _runner(self, **kwargs) -> Runner:
        defaults = dict(
            popen=self._popen,
            vram_free=lambda: 8 * 1024**3,
            ram_free=lambda: 16 * 1024**3,
            post=self._post,
            health=lambda url: True,
            clock=lambda: 1000.0,
            check_python=False,
        )
        defaults.update(kwargs)
        return Runner(**defaults)

    def test_guards_match_the_seat(self):
        self.assertEqual(GPU_MEMORY_FRACTION, 0.70)
        self.assertEqual(MIN_RAM_TO_LOAD, 6 * 1024**3)
        self.assertEqual(MIN_FREE_VRAM_BYTES, int(1.5 * 1024**3))
        # Long-run rule: 40 min (2400s). Legacy 180/400/600 caps are gone.
        self.assertEqual(SPEAK_DEADLINE_SECONDS, 40 * 60)
        self.assertEqual(REFERENCE_DEADLINE_SECONDS, 40 * 60)
        self.assertEqual(speak_deadline(""), SPEAK_DEADLINE_SECONDS)
        self.assertEqual(speak_deadline("/tmp/voice.wav"), REFERENCE_DEADLINE_SECONDS)
        self.assertEqual(IDLE_SECONDS, 600)
        root = Path(__file__).resolve().parents[1]
        kokoro = (root / "tts" / "kokoro_openai_server.py").read_text(encoding="utf-8")
        self.assertIn('device="cuda"', kokoro)
        self.assertNotIn("CUDA_VISIBLE_DEVICES", kokoro)
        for name in ("pasteit/runner.py", "pasteit/speech.py", "pasteit/api.py"):
            lines = (root / name).read_text(encoding="utf-8").splitlines()
            self.assertFalse(any(line.startswith("import torch") or line.startswith("from torch") for line in lines))

    def test_pill_starts_empty(self):
        runner = self._runner()
        try:
            self.assertEqual(runner.pill(), {"model": None, "queue": 0, "switching": None})
        finally:
            runner.shutdown()

    def test_refuses_low_ram_without_starting(self):
        runner = self._runner(ram_free=lambda: 1024**3)
        try:
            with self.assertRaises(PasteItError) as caught:
                runner.speak("kokoro", "Hello")
            self.assertIn("RAM", str(caught.exception))
            self.assertEqual(self.started, [])
        finally:
            runner.shutdown()

    def test_refuses_low_vram_without_starting(self):
        now = {"t": 0.0}

        def clock():
            now["t"] += 40
            return now["t"]

        runner = self._runner(vram_free=lambda: 100, clock=clock)
        try:
            with self.assertRaises(PasteItError) as caught:
                runner.speak("kokoro", "Hello")
            self.assertIn("VRAM", str(caught.exception))
            self.assertEqual(self.started, [])
        finally:
            runner.shutdown()

    def test_one_line_reports_kokoro(self):
        runner = self._runner()
        try:
            audio = runner.speak("kokoro", "Hello there")
            self.assertEqual(audio, b"RIFF")
            self.assertEqual(runner.pill()["model"], "Kokoro")
            self.assertEqual(runner.pill()["queue"], 0)
            self.assertIn("optimalx-voice", self.started[0].args[0])
            self.assertIn("8092", self.started[0].args)
            self.assertEqual(self.posts[0][1]["input"], "Hello there")
            self.assertEqual(self.timeouts[0], SPEAK_DEADLINE_SECONDS)
        finally:
            runner.shutdown()

    def test_a_new_clone_waits_longer_than_a_catalog_line(self):
        runner = self._runner()
        try:
            runner.speak(
                "chatterbox",
                "Hello, I am your new character voice.",
                voice="clone",
                extra={"reference_wav_path": "/tmp/voice.wav"},
            )
            self.assertEqual(self.timeouts[0], REFERENCE_DEADLINE_SECONDS)
            self.assertEqual(self.posts[0][1]["reference_wav_path"], "/tmp/voice.wav")
        finally:
            runner.shutdown()

    def test_swap_stops_the_holder(self):
        seen = []
        runner = self._runner(on_change=seen.append)
        try:
            runner.speak("kokoro", "one")
            first = self.started[0]
            runner.speak("voxcpm2", "two")
            self.assertIsNotNone(first.returncode)
            self.assertEqual(runner.pill()["model"], "Vox")
            self.assertIsNone(runner.pill()["switching"])
            self.assertIn("8091", self.started[1].args)
            self.assertIn("Vox", [event.get("switching") for event in seen])
        finally:
            runner.shutdown()

    def test_cancel_drops_the_queued_line(self):
        started = threading.Event()
        release = threading.Event()

        calls = {"n": 0}

        def post(url, payload, timeout=40 * 60):
            calls["n"] += 1
            started.set()
            release.wait(2)
            return b"RIFF"

        runner = self._runner(post=post)
        errors = []

        def later():
            try:
                runner.speak("kokoro", "later")
            except PasteItError as exc:
                errors.append(str(exc))

        first = threading.Thread(target=lambda: runner.speak("kokoro", "now"))
        try:
            first.start()
            self.assertTrue(started.wait(2))
            queued = threading.Thread(target=later)
            queued.start()
            for _ in range(50):
                if runner.status()["queue"] >= 1:
                    break
                time.sleep(0.01)
            dropped = runner.cancel()
            self.assertEqual(dropped["cancelled"], 1)
            release.set()
            first.join(2)
            queued.join(2)
            self.assertTrue(errors)
            self.assertEqual(calls["n"], 1)
        finally:
            release.set()
            runner.shutdown()

    def test_idle_unload_exits_the_process(self):
        now = {"t": 1000.0}
        runner = self._runner(clock=lambda: now["t"])
        try:
            runner.speak("kokoro", "hi")
            now["t"] = 1000 + IDLE_SECONDS + 1
            self.assertTrue(runner.unload_if_idle())
            self.assertIsNone(runner.pill()["model"])
            self.assertIsNotNone(self.started[0].returncode)
        finally:
            runner.shutdown()

    def test_a_live_line_holds_the_model(self):
        now = {"t": 1000.0}
        gate = threading.Event()

        def post(url, payload, timeout=40 * 60):
            gate.wait(2)
            return b"RIFF"

        runner = self._runner(clock=lambda: now["t"], post=post)
        worker = threading.Thread(target=lambda: runner.speak("kokoro", "hi"))
        try:
            worker.start()
            for _ in range(50):
                if runner.status()["engine"] == "kokoro":
                    break
                time.sleep(0.01)
            now["t"] = 1000 + IDLE_SECONDS + 5
            self.assertFalse(runner.unload_if_idle())
            self.assertEqual(runner.pill()["model"], "Kokoro")
        finally:
            gate.set()
            worker.join(2)
            runner.shutdown()


class SpeechRouteTest(unittest.TestCase):
    def test_studio_pill_and_catalog_without_a_process(self):
        tmp = tempfile.TemporaryDirectory()
        app = create_app(Path(tmp.name))
        try:
            studio = _request(app, "GET", "/api/studio")
            self.assertEqual(studio.status, 200)
            body = json.loads(studio.body)
            self.assertIsNone(body["model"])
            self.assertEqual(body["queue"], 0)
            self.assertIsNone(body["switching"])
            voices = _request(app, "GET", "/api/speech/voices")
            catalog = json.loads(voices.body)
            self.assertIn("af_bella", [row["id"] for row in catalog["voices"]["kokoro"]])
            status = _request(app, "GET", "/api/speech/status")
            self.assertIsNone(json.loads(status.body)["engine"])
        finally:
            app.state.runner.shutdown()
            app.state.store.close()
            tmp.cleanup()


def _request(app, method: str, path: str):
    messages: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        messages.append(message)

    scope = {
        "type": "http",
        "asgi": {"spec_version": "2.3", "version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(b"host", b"test")],
        "client": ("127.0.0.1", 0),
        "server": ("127.0.0.1", 80),
    }

    async def run():
        await app(scope, receive, send)

    anyio.run(run)
    status = 500
    chunks: list[bytes] = []
    for message in messages:
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body") or b"")
    return type("Response", (), {"status": status, "body": b"".join(chunks)})()
