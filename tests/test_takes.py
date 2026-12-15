"""Cloning-station takes. They do not start a speech process or the studio server."""

import io
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path

from pasteit.cache import AudioCache
from pasteit.errors import PasteItError
from pasteit.fx import check_length, filter_chain
from pasteit.render import plan_text
from pasteit.store import Store
from pasteit.takes import CLONE_LINE, TakeBook


def silence_wav(seconds: float, rate: int = 24000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * int(rate * seconds))
    return buffer.getvalue()


def stream_rate(path: Path) -> tuple[int, int]:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=sample_rate,channels",
            "-of",
            "csv=p=0",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    rate, channels = proc.stdout.strip().split(",")
    return int(rate), int(channels)


class FilterTest(unittest.TestCase):
    def test_level_is_last_and_spaces_are_fixed(self):
        dry = filter_chain(0, 1, "dry")
        self.assertNotIn("aecho", dry)
        self.assertNotIn("rubberband", dry)
        self.assertTrue(dry.endswith("loudnorm=I=-20:TP=-1.5:LRA=11,alimiter=limit=0.841395,aformat=sample_fmts=s16:channel_layouts=mono:sample_rates=48000"))
        pitched = filter_chain(2, 0.9, "hallway")
        self.assertIn("formant=preserved", pitched)
        self.assertIn("pitchq=quality", pitched)
        self.assertIn("atempo=0.9000", pitched)
        self.assertIn("aecho=0.8:0.88:60:0.3", pitched)
        self.assertLess(pitched.index("rubberband"), pitched.index("atempo"))
        self.assertLess(pitched.index("aecho"), pitched.index("loudnorm"))

        custom = filter_chain(3, 1.1, "robot", bass=4.5, treble=-2.0, quiver=0.4, formant=False)
        self.assertIn("formant=shifted", custom)
        self.assertIn("bass=g=4.5:f=180", custom)
        self.assertIn("treble=g=-2.0:f=3500", custom)
        self.assertIn("vibrato=f=5.5", custom)
        self.assertIn("flanger=", custom)

        with self.assertRaises(PasteItError):
            check_length(4.9)
        with self.assertRaises(PasteItError):
            check_length(15.1)
        check_length(5)
        check_length(15)


class TakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = Store(root / "studio.sqlite")
        self.book = TakeBook(root)
        self.project = self.store.create_project("Book")
        chapter = self.store.create_chapter(self.project["id"], "One")
        self.scene = self.store.create_scene(
            self.project["id"],
            chapter["id"],
            "Road",
            "Sarah: Hello there friend.\nTom: Goodbye for now.",
        )
        self.store.create_character(self.project["id"], "Sarah", engine="kokoro", voice_id="af_bella")
        self.store.create_character(self.project["id"], "Tom", engine="kokoro", voice_id="am_adam")
        self.wav = root / "source.wav"
        self.wav.write_bytes(silence_wav(6.5))
        self.spoken: list[str] = []

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _speak(self, engine, text, voice, reference):
        self.spoken.append(text)
        self.assertTrue(reference.endswith("preview.wav"))
        return silence_wav(1.0)

    def _keys(self):
        cache = AudioCache(Path(self.tmp.name) / "lines")
        chunks = plan_text(self.store, self.project["id"], self.store.get_scene(self.scene["id"])["draft"], cache)
        return {chunk.speaker: chunk.key for chunk in chunks}

    def test_preview_filters_without_speech_and_save_stales_one_character(self):
        take = self.book.from_file(self.store, self.project["id"], "Sarah", self.wav)
        with self.assertRaises(PasteItError):
            self.book.trim(take["id"], start=0, end=1)
        with self.assertRaises(PasteItError):
            self.book.save(self.store, take["id"])
        shaped = self.book.set_pitch(take["id"], 2)
        self.assertEqual(shaped["pitch"], 2)
        preview = self.book.preview(take["id"])
        self.assertEqual(self.spoken, [])
        path = self.book.audio_file(take["id"], "preview")
        self.assertEqual(stream_rate(path), (48000, 1))
        before = self._keys()
        tested = self.book.clone_test(take["id"], "chatterbox", self._speak)
        self.assertEqual(self.spoken, [CLONE_LINE])
        self.assertTrue(tested["can_save"])
        self.assertEqual(self.store.get_scene(self.scene["id"])["rendered_audio_path"], "")
        saved = self.book.save(self.store, take["id"])
        self.assertTrue(saved["path"].endswith(".wav"))
        self.assertEqual(saved["character"]["engine"], "chatterbox")
        self.assertEqual(saved["character"]["reference_wav_path"], saved["path"])
        after = self._keys()
        self.assertNotEqual(after["Sarah"], before["Sarah"])
        self.assertEqual(after["Tom"], before["Tom"])
        self.book.set_pitch(take["id"], -1)
        self.assertFalse(self.book.describe(take["id"])["can_save"])
        time.sleep(1.1)
        self.book.preview(take["id"])
        self.book.clone_test(take["id"], "voxcpm2", self._speak)
        self.book.save(self.store, take["id"])
        replaced = self._keys()
        self.assertNotEqual(replaced["Sarah"], after["Sarah"])
        self.assertEqual(replaced["Tom"], before["Tom"])
        self.assertEqual(list(Path(self.tmp.name).joinpath("lines").rglob("*.wav")), [])

    def test_catalog_take_and_a_clone_job_returns_immediately(self):
        entered = threading.Event()
        release = threading.Event()

        def catalog_speak(engine, text, voice):
            return silence_wav(6.5)

        take = self.book.from_catalog(self.store, self.project["id"], "Sarah", "kokoro", "bm_george", catalog_speak)
        self.assertGreater(take["end"] - take["start"], 5)

        def clone_speak(engine, text, voice, reference):
            entered.set()
            release.wait(5)
            return silence_wav(1)

        job = self.book.begin_clone(take["id"], "voxcpm2", clone_speak)
        self.assertIn("job_id", job)
        self.assertTrue(entered.wait(15))
        self.assertFalse(self.book.describe(take["id"])["can_save"])
        release.set()
        for _ in range(50):
            if self.book.describe(take["id"])["can_save"]:
                break
            time.sleep(0.05)
        self.assertTrue(self.book.describe(take["id"])["can_save"])
        self.book.discard(take["id"])
        with self.assertRaises(PasteItError):
            self.book.describe(take["id"])
