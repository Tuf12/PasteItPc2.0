"""Scene plan, lexicon, and stitch. No speech process and no server."""

import tempfile
import unittest
import wave
from pathlib import Path

from pasteit.audio import SCENE_RATE, join_scene_wav
from pasteit.cache import AudioCache, compute_chunk_key
from pasteit.errors import PasteItError
from pasteit.lexicon import apply_lexicon
from pasteit.render import plan_scene, render_scene, start_render
from pasteit.store import PALETTE, Store


def _wav(path: Path, rate: int, frames: int = 80) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x10" * frames)


def _wav_bytes(rate: int = 24000) -> bytes:
    folder = Path(tempfile.mkdtemp())
    path = folder / "tone.wav"
    _wav(path, rate)
    return path.read_bytes()


class LexiconTest(unittest.TestCase):
    def test_whole_word_and_chatterbox_tags(self):
        rows = [("Xylar", "zye-lar"), ("laugh", "ha")]
        spoken = apply_lexicon("Hello XYLAR [laugh] and xylophone", rows)
        self.assertEqual(spoken, "Hello zye-lar [laugh] and xylophone")


class CacheKeyTest(unittest.TestCase):
    def test_speed_and_gaps_are_not_in_the_key(self):
        speech = {
            "engine": "kokoro",
            "model": "hexgrad/Kokoro-82M",
            "voice": "af_bella",
            "instructions": "",
            "speed": 1.0,
        }
        slow = dict(speech, speed=1.5)
        self.assertEqual(compute_chunk_key("Hello", speech), compute_chunk_key("Hello", slow))
        self.assertNotEqual(
            compute_chunk_key("Hello", speech),
            compute_chunk_key("Hello", {**speech, "instructions": "whisper"}),
        )


class PlanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "studio.sqlite")
        self.cache = AudioCache(Path(self.tmp.name) / "lines")
        self.project = self.store.create_project("Book")
        chapter = self.store.create_chapter(self.project["id"], "One")
        self.scene = self.store.create_scene(
            self.project["id"],
            chapter["id"],
            "Kitchen",
            "\n".join(
                [
                    "INT. KITCHEN - NIGHT",
                    "The hills were quiet.",
                    "Sarah (whisper): [laugh] Hello Xylar",
                    "CUT TO:",
                    "(beat)",
                ]
            ),
        )
        self.store.set_lexicon(self.project["id"], "Xylar", "zye-lar")
        self.store.create_character(self.project["id"], "Sarah", engine="chatterbox", voice_id="builtin")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_silent_lines_notes_and_lexicon(self):
        chunks = plan_scene(self.store, self.scene["id"], self.cache, ensure=True)
        spoken = [chunk.spoken for chunk in chunks]
        self.assertEqual(spoken, ["The hills were quiet.", "[laugh] Hello zye-lar"])
        sarah = chunks[1]
        self.assertEqual(sarah.engine, "chatterbox")
        self.assertEqual(sarah.instructions, "[laugh]")
        self.assertNotIn("whisper", sarah.instructions)
        self.assertEqual(chunks[0].gap_ms, 0)
        self.assertEqual(chunks[1].gap_ms, 450)
        narrator = self.store.characters(self.project["id"])
        names = {card["name_key"]: card for card in narrator}
        self.assertEqual(names["narrator"]["engine"], "kokoro")
        self.assertEqual(names["narrator"]["color"], PALETTE[1])

    def test_kokoro_ignores_a_delivery_note(self):
        self.store.create_character(self.project["id"], "Narrator", engine="kokoro", voice_id="af_bella")
        scene = self.store.get_scene(self.scene["id"])
        self.store.write_draft(scene["id"], "Narrator (whisper): We go.", revision=scene["revision"])
        chunks = plan_scene(self.store, scene["id"], self.cache)
        self.assertEqual(chunks[0].spoken, "We go.")
        self.assertEqual(chunks[0].instructions, "")

    def test_long_turns_split_near_the_engine_limit(self):
        long_kokoro = "word " * 500
        long_box = "word " * 400
        chapter = self.store.create_chapter(self.project["id"], "Two")
        scene = self.store.create_scene(
            self.project["id"],
            chapter["id"],
            "Long",
            f"Narrator: {long_kokoro}\nSarah: {long_box}",
        )
        chunks = plan_scene(self.store, scene["id"], self.cache)
        kokoro = [chunk for chunk in chunks if chunk.engine == "kokoro"]
        box = [chunk for chunk in chunks if chunk.engine == "chatterbox"]
        self.assertGreater(len(kokoro), 1)
        self.assertGreater(len(box), 1)
        self.assertTrue(all(len(chunk.spoken) <= 1000 for chunk in kokoro))
        self.assertTrue(all(len(chunk.spoken) <= 240 for chunk in box))
        self.assertEqual(kokoro[1].gap_ms, 160)


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = Store(root / "studio.sqlite")
        self.cache = AudioCache(root / "lines")
        project = self.store.create_project("Book")
        self.project = project
        chapter = self.store.create_chapter(project["id"], "One")
        self.scene = self.store.create_scene(
            project["id"],
            chapter["id"],
            "Road",
            "Sarah: one\nThe road bent.\nSarah: two",
        )
        self.store.create_character(project["id"], "Sarah", engine="voxcpm2", voice_id="clear_narrator")
        self.store.create_character(project["id"], "Narrator", engine="kokoro", voice_id="af_bella")
        self.dest = root / "scene.wav"
        self.timeline = root / "scene.timeline.json"
        self.calls: list[str] = []

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _speak(self, chunk):
        self.calls.append(chunk.engine)
        return _wav_bytes(24000 if chunk.engine == "kokoro" else 48000)

    def _join(self, pieces, dest):
        self.joined = [(path.name, gap) for path, gap in pieces]
        _wav(dest, SCENE_RATE, 120)

    def test_engine_groups_keep_script_order(self):
        render_scene(
            self.store,
            self.scene["id"],
            self.cache,
            self._speak,
            self.dest,
            self.timeline,
            resident="kokoro",
            join=self._join,
        )
        self.assertEqual(self.calls, ["kokoro", "voxcpm2", "voxcpm2"])
        self.assertEqual([gap for _name, gap in self.joined], [0, 450, 450])
        self.assertTrue(self.dest.is_file())
        self.assertTrue(self.timeline.is_file())

    def test_a_changed_line_is_the_only_new_speech(self):
        render_scene(
            self.store,
            self.scene["id"],
            self.cache,
            self._speak,
            self.dest,
            self.timeline,
            join=self._join,
        )
        self.calls.clear()
        scene = self.store.get_scene(self.scene["id"])
        self.store.write_draft(scene["id"], "Sarah: one\nThe road bent west.\nSarah: two", revision=scene["revision"])
        render_scene(
            self.store,
            self.scene["id"],
            self.cache,
            self._speak,
            self.dest,
            self.timeline,
            join=self._join,
        )
        self.assertEqual(self.calls, ["kokoro"])

    def test_a_failed_join_keeps_the_line_cache(self):
        def fail(pieces, dest):
            raise PasteItError("ffmpeg failed")

        with self.assertRaises(PasteItError):
            render_scene(
                self.store,
                self.scene["id"],
                self.cache,
                self._speak,
                self.dest,
                self.timeline,
                join=fail,
            )
        self.assertGreater(len(list(self.cache.cache_dir.rglob("*.wav"))), 0)
        self.assertFalse(self.dest.exists())

    def test_job_id_returns_before_the_file(self):
        job_id = start_render(
            self.store,
            self.scene["id"],
            self.cache,
            self._speak,
            self.dest,
            self.timeline,
            join=self._join,
        )
        self.assertEqual(len(job_id), 12)
        for _ in range(50):
            if self.dest.is_file():
                break
            import time

            time.sleep(0.02)
        self.assertTrue(self.dest.is_file())


class JoinTest(unittest.TestCase):
    def test_every_turn_becomes_48k(self):
        tmp = tempfile.TemporaryDirectory()
        root = Path(tmp.name)
        try:
            quiet = root / "a.wav"
            wide = root / "b.wav"
            dest = root / "scene.wav"
            _wav(quiet, 24000)
            _wav(wide, 48000)
            join_scene_wav([(quiet, 0), (wide, 160)], dest)
            with wave.open(str(dest), "rb") as handle:
                self.assertEqual(handle.getframerate(), 48000)
                self.assertEqual(handle.getnchannels(), 1)
                self.assertEqual(handle.getsampwidth(), 2)
        finally:
            tmp.cleanup()
