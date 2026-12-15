"""Editor draft, revision, and speaker-color checks. No server and no speech."""

import unittest
from pathlib import Path
import tempfile

from pasteit.drafts import paint_lines, read_scene, search_project
from pasteit.errors import PasteItError
from pasteit.mcp_server import read_scene as read_scene_tool
from pasteit.mcp_server import replace_range, revert_scene, write_scene
from pasteit.parser import classify_lines
from pasteit.store import Store

MANUSCRIPT = "\n".join(
    [
        "INT. KITCHEN - NIGHT",
        "",
        "Sarah: We have to go.",
        "The narrator stayed.",
        "CUT TO:",
    ]
)


class ClassifyTest(unittest.TestCase):
    def test_headings_are_silent_and_speakers_differ(self):
        roles = {row["line"]: row for row in classify_lines(MANUSCRIPT)}
        self.assertTrue(roles[1]["silent"])
        self.assertIsNone(roles[1]["speaker"])
        self.assertEqual(roles[3]["speaker"], "Sarah")
        self.assertFalse(roles[3]["silent"])
        self.assertEqual(roles[4]["speaker"], "Narrator")
        self.assertTrue(roles[5]["silent"])

    def test_paint_uses_different_colors(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "studio.sqlite")
            try:
                project = store.create_project("Colors")
                painted = {row["line"]: row for row in paint_lines(store, project["id"], MANUSCRIPT)}
            finally:
                store.close()
        self.assertIsNone(painted[1]["color"])
        self.assertIsNone(painted[5]["color"])
        self.assertNotEqual(painted[3]["color"], painted[4]["color"])
        self.assertEqual(painted[3]["cache"], "hollow")
        self.assertIsNone(painted[1]["cache"])


class DraftToolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "studio.sqlite")
        project = self.store.create_project("Book")
        chapter = self.store.create_chapter(project["id"], "One")
        self.scene = self.store.create_scene(project["id"], chapter["id"], "Dock", draft="Hello\n")
        self.events = []
        self.store.add_listener(self.events.append)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_revision_conflict_does_not_clobber(self):
        with self.assertRaises(PasteItError) as caught:
            write_scene(self.store, self.scene["id"], "Nope", revision="stale")
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(self.store.get_scene(self.scene["id"])["draft"], "Hello\n")

    def test_write_replace_revert_and_search(self):
        written = write_scene(self.store, self.scene["id"], MANUSCRIPT, revision=self.scene["revision"])
        self.assertNotEqual(written["revision"], self.scene["revision"])
        self.assertTrue(self.events)
        replaced = replace_range(
            self.store,
            self.scene["id"],
            "Sarah: Stay.",
            revision=written["revision"],
            start_line=3,
            end_line=3,
        )
        self.assertIn("Sarah: Stay.", replaced["draft"])
        self.assertIn("INT. KITCHEN - NIGHT", replaced["draft"])
        restored = revert_scene(self.store, self.scene["id"])
        self.assertEqual(restored["draft"], MANUSCRIPT)
        found = search_project(self.store, self.scene["project_id"], "Sarah")
        self.assertTrue(any(hit["speaker"] == "Sarah" for hit in found["hits"]))
        loaded = read_scene_tool(self.store, self.scene["id"])
        self.assertEqual(loaded["revision"], restored["revision"])
        self.assertEqual(loaded["lines"][0]["n"], 1)
        self.assertIsNone(loaded["duration_ms"])
        self.assertTrue(loaded["turns"])

    def test_read_scene_matches_the_store(self):
        body = read_scene(self.store, self.scene["id"])
        self.assertEqual(body["draft"], "Hello\n")
        self.assertEqual(body["revision"], self.scene["revision"])
