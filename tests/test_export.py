"""Export and the bed mix. They do not start a speech process or the studio server."""

import io
import json
import subprocess
import tempfile
import time
import unittest
import wave
from pathlib import Path

from pasteit.cache import AudioCache
from pasteit.errors import PasteItError
from pasteit.export import ExportBook, clear_project_lines, delete_unused_lines, mix_bed, run_export
from pasteit.player import Player
from pasteit.render import plan_text
from pasteit.store import Store


def tone_wav(seconds: float, rate: int = 48000) -> bytes:
    buffer = io.BytesIO()
    frame = b"\x00\x10"
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(frame * int(rate * seconds))
    return buffer.getvalue()


def probe_chapters(path: Path) -> list[dict]:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_chapters", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(proc.stdout).get("chapters") or []


def probe_tags(path: Path) -> dict:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json", str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(proc.stdout).get("format", {}).get("tags") or {}


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "studio.sqlite")
        self.project = self.store.create_project("Book", author="Ada")
        self.one = self.store.create_chapter(self.project["id"], "First")
        self.two = self.store.create_chapter(self.project["id"], "Second")
        self.scene_a = self.store.create_scene(self.project["id"], self.one["id"], "Road", "Hello there.")
        self.scene_b = self.store.create_scene(self.project["id"], self.two["id"], "Hill", "Goodbye now.")
        self.wav_a = self.root / "a.wav"
        self.wav_b = self.root / "b.wav"
        self.wav_a.write_bytes(tone_wav(0.4))
        self.wav_b.write_bytes(tone_wav(0.6))
        self.store.set_scene_audio(self.scene_a["id"], str(self.wav_a), "")
        self.store.set_scene_audio(self.scene_b["id"], str(self.wav_b), "")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_m4b_chapters_and_mp3_tags(self):
        cover = self.root / "cover.png"
        cover.write_bytes(
            bytes.fromhex(
                "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
                "0000000c4944415408d763f8cfc000000301010018dd8db40000000049454e44ae426082"
            )
        )
        self.store.update_project(self.project["id"], cover_path=str(cover))
        book = self.root / "book.m4b"
        run_export(self.store, self.root, self.project["id"], "project", "m4b", dest=book)
        chapters = probe_chapters(book)
        self.assertEqual([chapter["tags"]["title"] for chapter in chapters], ["First", "Second"])
        self.assertAlmostEqual(float(chapters[0]["start_time"]), 0, places=2)
        self.assertAlmostEqual(float(chapters[1]["start_time"]), 0.4, places=2)
        self.assertEqual(book.suffix, ".m4b")
        self.assertTrue(self.wav_a.is_file())

        jobs = ExportBook(self.root)
        started = jobs.start(self.store, self.project["id"], "chapter", "mp3", chapter_id=self.one["id"])
        self.assertIn("job_id", started)
        status = {}
        for _ in range(40):
            status = jobs.status(started["job_id"])
            if status["status"] in {"done", "error"}:
                break
            time.sleep(0.05)
        self.assertEqual(status["status"], "done", status.get("detail"))
        tags = {key.lower(): value for key, value in probe_tags(jobs.file(started["job_id"])).items()}
        self.assertEqual(tags.get("artist"), "Ada")
        self.assertEqual(tags.get("album"), "First")

    def test_bed_mix_leaves_the_line_cache(self):
        cache = AudioCache(self.root / "cache" / "lines")
        kept = cache.put_bytes("ab" * 16, tone_wav(0.2))
        bed = self.root / "rain.wav"
        bed.write_bytes(tone_wav(0.2))
        self.store.set_ambient_bed(self.scene_a["id"], path=str(bed), duck_db=6, duck_release_ms=200)
        mixed = self.root / "mixed.wav"
        mix_bed(self.wav_a, bed, mixed, 6, 200, stereo=False)
        self.assertTrue(mixed.is_file())
        self.assertGreater(mixed.stat().st_size, 0)
        self.assertTrue(kept.is_file())
        with self.assertRaises(PasteItError):
            bare = self.store.create_scene(self.project["id"], self.one["id"], "Quiet", "Nothing yet.")
            run_export(self.store, self.root, self.project["id"], "scene", "mp3", scene_id=bare["id"])

    def test_line_cleanup_is_split_three_ways(self):
        cache = AudioCache(self.root / "cache" / "lines")
        key = plan_text(self.store, self.project["id"], "Hello there.", cache)[0].key
        cache.put_bytes(key, tone_wav(0.2))
        orphan = cache.put_bytes("cd" * 16, tone_wav(0.2))
        other = self.store.create_project("Other")
        self.store.create_chapter(other["id"], "One")
        cleared = clear_project_lines(self.store, cache, self.project["id"])
        self.assertGreaterEqual(cleared["removed"], 1)
        self.assertFalse(cache.has(key))
        self.assertTrue(orphan.is_file())
        removed = delete_unused_lines(self.store, cache, self.project["id"])
        self.assertGreaterEqual(removed["removed"], 1)
        self.assertFalse(orphan.is_file())

    def test_project_playback_steps_by_chapter(self):
        player = Player()
        player.report(scene_id=self.scene_a["id"], assembly="project", time=0.1, chapter_id=self.one["id"])
        from pasteit.mcp_server import player_control

        command = player_control(player, self.store, "next")
        self.assertAlmostEqual(command["time"], 0.4, places=2)
        self.assertEqual(command["assembly"], "project")
