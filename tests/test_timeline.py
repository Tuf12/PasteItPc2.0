"""Unit tests for Timeline & Alignment engine."""

import tempfile
import unittest
from pathlib import Path

from pasteit.parser import DialogueSegment
from pasteit.timeline import AudioTimeline, TimelineSegment, build_timeline


def dummy_wav(path: Path, seconds: float = 1.0) -> Path:
    import io
    import wave

    frames = max(1, int(16000 * seconds))
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * frames)
    path.write_bytes(buffer.getvalue())
    return path


class TimelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_timeline_cumulative_timestamps(self):
        wav1 = dummy_wav(self.folder / "seg1.wav", seconds=2.0)
        wav2 = dummy_wav(self.folder / "seg2.wav", seconds=1.5)

        seg1 = DialogueSegment(speaker="Narrator", text="The night was cold.", index=0)
        seg2 = DialogueSegment(speaker="Arthur", text="Did you hear that?", index=1)

        # seg1 has gap_ms=0, seg2 has gap_ms=450 (conversational gap)
        items = [(seg1, wav1, 0), (seg2, wav2, 450)]
        source_text = "The night was cold. Did you hear that?"

        timeline = build_timeline(items, source_text=source_text)
        self.assertEqual(len(timeline.segments), 2)

        s1 = timeline.segments[0]
        self.assertAlmostEqual(s1.start, 0.0, places=2)
        self.assertAlmostEqual(s1.duration, 2.0, places=2)
        self.assertAlmostEqual(s1.end, 2.0, places=2)
        self.assertEqual(s1.speaker, "Narrator")

        s2 = timeline.segments[1]
        # start should be 2.0 + 0.45 = 2.45
        self.assertAlmostEqual(s2.start, 2.45, places=2)
        self.assertAlmostEqual(s2.duration, 1.5, places=2)
        self.assertAlmostEqual(s2.end, 3.95, places=2)
        self.assertEqual(s2.speaker, "Arthur")

        self.assertAlmostEqual(timeline.total_duration, 3.95, places=2)

    def test_find_segment_at_time(self):
        wav1 = dummy_wav(self.folder / "w1.wav", seconds=2.0)
        wav2 = dummy_wav(self.folder / "w2.wav", seconds=2.0)

        seg1 = DialogueSegment(speaker="Narrator", text="Part 1", index=0)
        seg2 = DialogueSegment(speaker="Hero", text="Part 2", index=1)
        items = [(seg1, wav1, 0), (seg2, wav2, 500)]

        timeline = build_timeline(items)

        # At 1.0s, should be seg1
        match1 = timeline.find_segment_at_time(1.0)
        self.assertIsNotNone(match1)
        self.assertEqual(match1.speaker, "Narrator")

        # In the pause gap between 2.0 and 2.5, snaps to incoming seg2
        match_gap = timeline.find_segment_at_time(2.2)
        self.assertIsNotNone(match_gap)
        self.assertEqual(match_gap.speaker, "Hero")

        # At 3.0s, should be seg2
        match2 = timeline.find_segment_at_time(3.0)
        self.assertIsNotNone(match2)
        self.assertEqual(match2.speaker, "Hero")

    def test_save_and_load_manifest(self):
        manifest_path = self.folder / "timeline.json"
        wav = dummy_wav(self.folder / "w.wav", seconds=1.0)
        seg = DialogueSegment(speaker="Voice", text="Hello", index=0)
        timeline = build_timeline([(seg, wav, 0)])
        timeline.save(manifest_path)

        self.assertTrue(manifest_path.is_file())
        loaded = AudioTimeline.load(manifest_path)
        self.assertIsNotNone(loaded)
        self.assertEqual(len(loaded.segments), 1)
        self.assertEqual(loaded.segments[0].speaker, "Voice")
        self.assertEqual(loaded.segments[0].text, "Hello")


if __name__ == "__main__":
    unittest.main()
