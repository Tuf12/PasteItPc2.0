"""Selection previews. They do not start a speech process or write the scene file."""

import tempfile
import unittest
from pathlib import Path

from pasteit.cache import AudioCache
from pasteit.errors import PasteItError
from pasteit.preview import PreviewGate, speak_selection
from pasteit.store import Store


def _wav() -> bytes:
    return b"RIFF" + b"\x00" * 32


class PreviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = Store(root / "studio.sqlite")
        self.lines = AudioCache(root / "lines")
        self.previews = AudioCache(root / "previews")
        project = self.store.create_project("Book")
        self.project = project
        chapter = self.store.create_chapter(project["id"], "One")
        self.scene = self.store.create_scene(
            project["id"],
            chapter["id"],
            "Road",
            "SARAH\nWe have to go.\nThe road bent.",
        )
        self.store.create_character(project["id"], "Sarah", engine="kokoro", voice_id="af_bella")
        self.store.set_lexicon(project["id"], "Xylar", "zye-lar")
        self.calls: list[str] = []

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _speak(self, chunk):
        self.calls.append(chunk.spoken)
        return _wav()

    def test_no_cue_uses_the_speaker_above_and_the_lexicon(self):
        self.store.write_draft(
            self.scene["id"],
            "SARAH\nHello Xylar",
            revision=self.store.get_scene(self.scene["id"])["revision"],
        )
        result = speak_selection(
            self.store,
            self.scene["id"],
            "Hello Xylar",
            2,
            self.lines,
            self.previews,
            self._speak,
        )
        self.assertEqual(self.calls, ["Hello zye-lar"])
        self.assertEqual(result["kind"], "previews")
        self.assertEqual(self.store.get_scene(self.scene["id"])["rendered_audio_path"], "")
        self.assertEqual(list(self.lines.cache_dir.rglob("*.wav")), [])
        self.assertTrue(result["url"].startswith("/api/audio/previews/"))

    def test_a_cached_full_turn_does_not_speak(self):
        from pasteit.render import plan_text

        chunks = plan_text(self.store, self.project["id"], "Sarah: We have to go.", self.lines)
        self.lines.put_bytes(chunks[0].key, _wav())
        result = speak_selection(
            self.store,
            self.scene["id"],
            "Sarah: We have to go.",
            1,
            self.lines,
            self.previews,
            self._speak,
        )
        self.assertEqual(self.calls, [])
        self.assertEqual(result["spoken"], 0)
        self.assertIn("/api/audio/lines/", result["url"])

    def test_several_turns_stay_a_preview(self):
        self.store.create_character(self.project["id"], "Tom", engine="voxcpm2", voice_id="clear_narrator")
        joined = []

        def join(pieces, dest):
            joined.append(len(pieces))
            dest.write_bytes(_wav())

        result = speak_selection(
            self.store,
            self.scene["id"],
            "Sarah: one\nTom: two",
            1,
            self.lines,
            self.previews,
            self._speak,
            join=join,
        )
        self.assertEqual(joined, [2])
        self.assertEqual(result["kind"], "previews")
        self.assertEqual(self.store.get_scene(self.scene["id"])["rendered_audio_path"], "")
        self.assertGreater(len(list(self.previews.cache_dir.rglob("*.wav"))), 0)

    def test_cancel_drops_the_queued_chunk(self):
        gate = PreviewGate()
        token = gate.token()

        def speak(chunk):
            self.calls.append(chunk.spoken)
            gate.cancel()
            return _wav()

        with self.assertRaises(PasteItError):
            speak_selection(
                self.store,
                self.scene["id"],
                "Sarah: one\nTom: two",
                1,
                self.lines,
                self.previews,
                speak,
                gate=gate,
                token=token,
            )
        self.assertEqual(len(self.calls), 1)

    def test_empty_previews_leaves_line_audio(self):
        self.previews.put_bytes("ab" * 16, _wav())
        self.lines.put_bytes("cd" * 16, _wav())
        removed = self.previews.clear()
        self.assertGreater(removed, 0)
        self.assertEqual(list(self.previews.cache_dir.rglob("*.wav")), [])
        self.assertEqual(len(list(self.lines.cache_dir.rglob("*.wav"))), 1)
