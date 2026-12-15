"""Project store checks. They do not start a server or a speech process."""

import json
import tempfile
import unittest
from pathlib import Path

import anyio

from pasteit.api import create_app
from pasteit.mcp_server import TOOLS
from pasteit.store import Store


def _files(root: Path) -> list[str]:
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*"))


class ToolShapeTest(unittest.TestCase):
    def test_phase_tools_and_destructive_hints(self):
        by_name = {tool.name: tool for tool in TOOLS}
        expected = {
            "list_projects",
            "open_project",
            "create_project",
            "update_project",
            "delete_project",
            "list_tree",
            "create_chapter",
            "create_scene",
            "rename_node",
            "move_scene",
            "reorder_chapters",
            "delete_chapter",
            "delete_scene",
            "import_file",
            "focus_scene",
            "get_studio_state",
            "read_scene",
            "write_scene",
            "replace_range",
            "revert_scene",
            "search_project",
            "speech_status",
            "cancel_speech",
            "list_catalog_voices",
            "render",
            "list_roster",
            "create_character",
            "update_character",
            "delete_character",
            "merge_characters",
            "assign_voice",
            "get_lexicon",
            "set_lexicon",
            "get_player_state",
            "player_control",
            "speak_selection",
            "empty_previews",
            "create_take_from_file",
            "create_take_from_catalog",
            "trim_take",
            "set_take_pitch",
            "set_take_pace",
            "set_take_space",
            "preview_take",
            "clone_test",
            "save_voice",
            "discard_take",
            "get_ambient_bed",
            "set_ambient_bed",
            "export_audio",
            "export_status",
            "delete_unused_lines",
            "clear_project_lines",
        }
        self.assertEqual(set(by_name), expected)
        for name in ("delete_project", "delete_chapter", "delete_scene", "delete_character", "delete_unused_lines", "clear_project_lines"):
            self.assertTrue(by_name[name].destructive)
            self.assertTrue(by_name[name].hints()["destructiveHint"])
        self.assertTrue(by_name["list_projects"].read_only)
        self.assertNotIn("pitch", by_name)


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "studio.sqlite")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_order_is_explicit_and_move_leaves_audio(self):
        project = self.store.create_project("Harbor", author="Ada", default_engine="kokoro")
        self.assertEqual(project["same_speaker_gap_ms"], 160)
        self.assertEqual(project["speaker_change_gap_ms"], 450)
        zebra = self.store.create_chapter(project["id"], "Zebra")
        alpha = self.store.create_chapter(project["id"], "Alpha")
        later = self.store.create_chapter(zebra["project_id"], "Middle", position=1)
        tree = self.store.list_tree(project["id"])
        self.assertEqual(
            [chapter["title"] for chapter in tree["chapters"]],
            ["Zebra", "Middle", "Alpha"],
        )
        scene = self.store.create_scene(project["id"], zebra["id"], "Dock", draft="hello")
        with self.store._tx():
            self.store._db.execute(
                "UPDATE scenes SET rendered_audio_path=?, timeline_path=? WHERE id=?",
                ("/tmp/scene.wav", "/tmp/scene.json", scene["id"]),
            )
        moved = self.store.move_scene(scene["id"], alpha["id"], position=0)
        self.assertEqual(moved["chapter_id"], alpha["id"])
        self.assertEqual(moved["rendered_audio_path"], "/tmp/scene.wav")
        self.assertEqual(moved["timeline_path"], "/tmp/scene.json")
        self.assertEqual(moved["position"], 0)
        renamed = self.store.rename_node("scene", scene["id"], "Pier")
        self.assertEqual(renamed["title"], "Pier")
        self.assertEqual(renamed["rendered_audio_path"], "/tmp/scene.wav")
        self.store.reorder_chapters(project["id"], [alpha["id"], zebra["id"], later["id"]])
        ordered = self.store.list_tree(project["id"])
        self.assertEqual(
            [chapter["title"] for chapter in ordered["chapters"]],
            ["Alpha", "Zebra", "Middle"],
        )
        self.assertEqual(ordered["chapters"][0]["scenes"][0]["cache"]["cached"], 0)
        self.assertIsNone(ordered["chapters"][0]["scenes"][0]["duration_ms"])

    def test_import_round_trip_and_revision(self):
        manuscript = Path(self.tmp.name) / "Night.fountain"
        text = "INT. KITCHEN - NIGHT\n\nSARAH\nWe have to go.\n"
        manuscript.write_text(text, encoding="utf-8")
        imported = self.store.import_file(manuscript)
        scene = imported["scene"]
        self.assertEqual(scene["draft"], text)
        self.assertEqual(scene["title"], "Night")
        first = scene["revision"]
        self.assertEqual(len(self.store.scene_revisions(scene["id"])), 1)
        replacement = manuscript.with_name("next.txt")
        replacement.write_text(text + "Now.\n", encoding="utf-8")
        again = self.store.import_file(replacement, scene_id=scene["id"])
        self.assertEqual(again["scene"]["draft"], text + "Now.\n")
        self.assertNotEqual(again["scene"]["revision"], first)
        self.assertEqual(again["scene"]["rendered_audio_path"], "")
        snapshots = [row["snapshot"] for row in self.store.scene_revisions(scene["id"])]
        self.assertEqual(snapshots, [text, text + "Now.\n"])

    def test_lexicon_is_one_word_and_case_insensitive(self):
        project = self.store.create_project("Words")
        row = self.store.set_lexicon(project["id"], "Hello", "heh-loh")
        self.assertEqual(row["spoken"], "heh-loh")
        again = self.store.set_lexicon(project["id"], "hello", "heh-lo")
        self.assertEqual(again["id"], row["id"])
        self.assertEqual(again["spoken"], "heh-lo")
        with self.assertRaises(Exception):
            self.store.set_lexicon(project["id"], "hello there", "hi")

    def test_library_import_reads_only_and_drops_pitch(self):
        library = Path(self.tmp.name) / "pasteit"
        item = library / "library" / "abc123"
        item.mkdir(parents=True)
        (item / "meta.json").write_text(json.dumps({"title": "Old Harbor"}) + "\n", encoding="utf-8")
        (item / "source.txt").write_text("Sarah said hello.\n", encoding="utf-8")
        (item / "book.mp3").write_bytes(b"not-audio")
        (item / "roster.json").write_text(
            json.dumps(
                {
                    "characters": [
                        {
                            "name": "Sarah",
                            "engine": "voxcpm2",
                            "voice": "warm_woman",
                            "pitch_semitones": 3,
                            "instructions": "whisper",
                            "color": "#112233",
                        },
                        {"name": "SARAH", "engine": "kokoro", "voice": "af_bella"},
                    ]
                }
            ),
            encoding="utf-8",
        )
        before = _files(library)
        source_bytes = (item / "source.txt").read_bytes()
        mp3_bytes = (item / "book.mp3").read_bytes()
        result = self.store.import_library(library)
        self.assertEqual(_files(library), before)
        self.assertEqual((item / "source.txt").read_bytes(), source_bytes)
        self.assertEqual((item / "book.mp3").read_bytes(), mp3_bytes)
        self.assertEqual(len(result["projects"]), 1)
        project_id = result["projects"][0]
        tree = self.store.list_tree(project_id)
        self.assertEqual(tree["chapters"][0]["title"], "Chapter 1")
        scene_id = tree["chapters"][0]["scenes"][0]["id"]
        self.assertEqual(self.store.get_scene(scene_id)["draft"], "Sarah said hello.\n")
        cast = self.store.characters(project_id)
        self.assertEqual(len(cast), 1)
        self.assertEqual(cast[0]["name"], "Sarah")
        self.assertEqual(cast[0]["voice_id"], "warm_woman")
        self.assertEqual(cast[0]["delivery_instructions"], "whisper")
        self.assertNotIn("pitch_semitones", cast[0])
        columns = [
            row[1]
            for row in self.store._db.execute("PRAGMA table_info(characters)")
        ]
        self.assertNotIn("pitch_semitones", columns)


class _Response:
    def __init__(self, status: int, body: bytes) -> None:
        self.status_code = status
        self._body = body

    def json(self) -> dict:
        return json.loads(self._body.decode() or "null")


def _request(app, method: str, path: str, payload: dict | None = None) -> _Response:
    """Call the ASGI app in this process. Does not bind a port."""
    raw = b"" if payload is None else json.dumps(payload).encode()
    messages: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": raw, "more_body": False}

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
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(raw)).encode()),
            (b"host", b"test"),
        ],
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
    return _Response(status, b"".join(chunks))


class ApiStoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(Path(self.tmp.name))

    def tearDown(self):
        self.app.state.store.close()
        self.tmp.cleanup()

    def _post(self, path: str, payload: dict) -> _Response:
        return _request(self.app, "POST", path, payload)

    def _get(self, path: str) -> _Response:
        return _request(self.app, "GET", path)

    def test_api_round_trip_rename_reorder_and_move(self):
        created = self._post("/api/projects", {"title": "Book", "author": "Ada"})
        self.assertEqual(created.status_code, 200)
        project_id = created.json()["id"]
        self.assertEqual(created.json()["same_speaker_gap_ms"], 160)
        first = self._post(f"/api/projects/{project_id}/chapters", {"title": "Zebra"})
        second = self._post(f"/api/projects/{project_id}/chapters", {"title": "Alpha"})
        self.assertEqual(first.status_code, 200)
        zebra = first.json()["id"]
        alpha = second.json()["id"]
        scene = self._post(
            f"/api/projects/{project_id}/chapters/{zebra}/scenes",
            {"title": "One", "draft": "line"},
        )
        self.assertEqual(scene.status_code, 200)
        scene_id = scene.json()["id"]
        renamed = self._post("/api/rename", {"kind": "scene", "id": scene_id, "title": "Two"})
        self.assertEqual(renamed.json()["title"], "Two")
        reordered = self._post(
            f"/api/projects/{project_id}/chapters/reorder",
            {"chapter_ids": [alpha, zebra]},
        )
        self.assertEqual(
            [chapter["title"] for chapter in reordered.json()["chapters"]],
            ["Alpha", "Zebra"],
        )
        moved = self._post(
            f"/api/scenes/{scene_id}/move",
            {"chapter_id": alpha, "position": 0},
        )
        self.assertEqual(moved.status_code, 200)
        self.assertEqual(moved.json()["chapter_id"], alpha)
        self.assertEqual(moved.json()["rendered_audio_path"], "")
        manuscript = Path(self.tmp.name) / "page.md"
        manuscript.write_text("# Hello\n\nThere.\n", encoding="utf-8")
        imported = self._post("/api/import", {"path": str(manuscript)})
        self.assertEqual(imported.status_code, 200)
        imported_id = imported.json()["scene"]["id"]
        fetched = self._get(f"/api/scenes/{imported_id}")
        self.assertEqual(fetched.json()["draft"], "# Hello\n\nThere.\n")
        state = self._get("/api/studio")
        self.assertEqual(state.json()["scene_title"], "page")
        self.assertIsNone(state.json()["model"])
        self.assertEqual(state.json()["queue"], 0)
        self.assertIsNone(state.json()["player"])
