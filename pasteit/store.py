"""SQLite project tree. Order is explicit, and this store never writes the old library.

One database holds projects, chapters, scenes, character cards, the
lexicon, and which scene is focused. Positions are rewritten as 0..n
whenever a chapter or scene moves, so order does not depend on
insertion time.

Listeners run after the outer transaction commits. Nested _tx() calls
share that commit, which is why _depth exists.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from pasteit.errors import PasteItError

# Colors handed out to characters that do not have a saved card yet.
# Narrator keeps its own warm gray in drafts.py.
PALETTE = (
    "#3b82f6",
    "#10b981",
    "#8b5cf6",
    "#f59e0b",
    "#ec4899",
    "#06b6d4",
    "#f97316",
    "#6366f1",
)
ENGINES = ("kokoro", "voxcpm2", "chatterbox")
IMPORT_SUFFIXES = {".txt", ".md", ".markdown", ".fountain"}
MAX_FILE_BYTES = 5_000_000
SAME_SPEAKER_GAP_MS = 160
SPEAKER_CHANGE_GAP_MS = 450

# focus is a single row (id = 1). It is the scene the studio opens on.
_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    cover_path TEXT NOT NULL DEFAULT '',
    default_engine TEXT NOT NULL DEFAULT 'kokoro',
    same_speaker_gap_ms INTEGER NOT NULL DEFAULT 160,
    speaker_change_gap_ms INTEGER NOT NULL DEFAULT 450,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chapters (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    position INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS scenes (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    chapter_id TEXT NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    draft TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL,
    revision TEXT NOT NULL,
    rendered_audio_path TEXT NOT NULL DEFAULT '',
    timeline_path TEXT NOT NULL DEFAULT '',
    ambient_bed_path TEXT NOT NULL DEFAULT '',
    duck_db REAL NOT NULL DEFAULT 6,
    duck_release_ms INTEGER NOT NULL DEFAULT 200
);
CREATE TABLE IF NOT EXISTS scene_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scene_id TEXT NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
    revision TEXT NOT NULL,
    snapshot TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS characters (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL,
    color TEXT NOT NULL,
    engine TEXT NOT NULL,
    voice_id TEXT NOT NULL DEFAULT '',
    reference_wav_path TEXT NOT NULL DEFAULT '',
    delivery_instructions TEXT NOT NULL DEFAULT '',
    UNIQUE(project_id, name_key)
);
CREATE TABLE IF NOT EXISTS lexicon (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    written TEXT NOT NULL,
    written_key TEXT NOT NULL,
    spoken TEXT NOT NULL,
    UNIQUE(project_id, written_key)
);
CREATE TABLE IF NOT EXISTS focus (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    project_id TEXT,
    chapter_id TEXT,
    scene_id TEXT,
    mode TEXT NOT NULL DEFAULT 'write'
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _new_id() -> str:
    return uuid.uuid4().hex[:12]


def _title(value: str, *, fallback: str | None = None) -> str:
    text = (value or "").strip()
    if not text:
        if fallback is not None:
            return fallback
        raise PasteItError("A title is required")
    return text[:200]


def _engine(value: str | None) -> str:
    engine = (value or "kokoro").strip().lower()
    if engine not in ENGINES:
        raise PasteItError("Engine must be kokoro, voxcpm2, or chatterbox")
    return engine


def _gap(value: int) -> int:
    gap = int(value)
    if gap < 0 or gap > 10_000:
        raise PasteItError("That pause is out of range")
    return gap


def _read_utf8(path: Path) -> str:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise PasteItError("That file is larger than 5 MB")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise PasteItError("That file is not UTF-8 text") from exc


def read_import_file(path: Path) -> tuple[str, Path]:
    """Read a manuscript. Does not write the file."""
    file = Path(path).expanduser().resolve()
    if not file.is_file():
        raise PasteItError(f"File not found: {file}", 404)
    if file.suffix.lower() not in IMPORT_SUFFIXES:
        raise PasteItError("Open a .txt, .md, or .fountain file")
    text = _read_utf8(file)
    if not text.strip():
        raise PasteItError("There is no text to read")
    return text, file


class Store:
    def __init__(self, db_path: Path) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._listeners: list = []
        self._depth = 0
        self._emit_after = False
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript(_SCHEMA)
        self._db.execute(
            "INSERT OR IGNORE INTO focus (id, mode) VALUES (1, 'write')"
        )
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def add_listener(self, callback) -> None:
        self._listeners.append(callback)

    @contextmanager
    def _tx(self) -> Iterator[None]:
        """One lock, and a commit only on the outermost call.

        _mark() asks for a store event. The event is published after
        commit, outside the lock, so a listener can read the new row.
        """
        pending: list = []
        with self._lock:
            outer = self._depth == 0
            self._depth += 1
            if outer:
                self._emit_after = False
            try:
                yield
                if outer:
                    self._db.commit()
                    if self._emit_after:
                        pending = list(self._listeners)
            except Exception:
                if outer:
                    self._db.rollback()
                raise
            finally:
                self._depth -= 1
        for callback in pending:
            try:
                callback({"type": "store"})
            except Exception:
                continue

    def _mark(self) -> None:
        self._emit_after = True

    def create_project(self, title: str, author: str = "", default_engine: str = "kokoro") -> dict:
        with self._tx():
            self._mark()
            project = self._insert_project(title, author, default_engine)
            focus = self._focus_row()
            if not focus["project_id"]:
                self._set_focus(project["id"], None, None)
            return project

    def update_project(self, project_id: str, **fields: object) -> dict:
        allowed = {
            "title",
            "author",
            "cover_path",
            "default_engine",
            "same_speaker_gap_ms",
            "speaker_change_gap_ms",
        }
        unknown = set(fields) - allowed
        if unknown:
            raise PasteItError(f"Unknown project fields: {', '.join(sorted(unknown))}")
        with self._tx():
            current = self._project_row(project_id)
            updates: dict[str, object] = {}
            if "title" in fields:
                updates["title"] = _title(str(fields["title"]))
            if "author" in fields:
                updates["author"] = str(fields["author"] or "")
            if "cover_path" in fields:
                updates["cover_path"] = str(fields["cover_path"] or "")
            if "default_engine" in fields:
                updates["default_engine"] = _engine(str(fields["default_engine"]))
            if "same_speaker_gap_ms" in fields:
                updates["same_speaker_gap_ms"] = _gap(int(fields["same_speaker_gap_ms"]))  # type: ignore[arg-type]
            if "speaker_change_gap_ms" in fields:
                updates["speaker_change_gap_ms"] = _gap(int(fields["speaker_change_gap_ms"]))  # type: ignore[arg-type]
            if updates:
                self._mark()
                updates["updated_at"] = _now()
                assignments = ", ".join(f"{key}=?" for key in updates)
                self._db.execute(
                    f"UPDATE projects SET {assignments} WHERE id=?",
                    (*updates.values(), project_id),
                )
            else:
                return current
            return self._project_row(project_id)

    def delete_project(self, project_id: str) -> dict:
        with self._tx():
            self._mark()
            self._project_row(project_id)
            focus = self._focus_row()
            self._db.execute("DELETE FROM projects WHERE id=?", (project_id,))
            if focus["project_id"] == project_id:
                self._set_focus(None, None, None)
            return {"deleted": project_id}

    def list_projects(self) -> list[dict]:
        with self._tx():
            rows = self._db.execute(
                "SELECT * FROM projects ORDER BY updated_at DESC, id"
            ).fetchall()
            return [dict(row) for row in rows]

    def open_project(self, project_id: str) -> dict:
        with self._tx():
            self._mark()
            project = self._project_row(project_id)
            chapter_id, scene_id = self._first_scene(project_id)
            self._set_focus(project_id, chapter_id, scene_id)
            return project

    def list_tree(self, project_id: str) -> dict:
        with self._tx():
            self._project_row(project_id)
            chapters = []
            for chapter in self._chapter_rows(project_id):
                scenes = []
                for scene in self._scene_rows(chapter["id"]):
                    scenes.append(
                        {
                            "id": scene["id"],
                            "title": scene["title"],
                            "position": scene["position"],
                            "duration_ms": None,
                            "cache": {"cached": 0, "stale": 0, "generating": 0},
                        }
                    )
                chapters.append(
                    {
                        "id": chapter["id"],
                        "title": chapter["title"],
                        "position": chapter["position"],
                        "scenes": scenes,
                    }
                )
            return {"project_id": project_id, "chapters": chapters}

    def create_chapter(self, project_id: str, title: str, position: int | None = None) -> dict:
        with self._tx():
            self._mark()
            self._project_row(project_id)
            chapter = self._insert_chapter(project_id, title, position)
            self._touch(project_id)
            return chapter

    def create_scene(
        self,
        project_id: str,
        chapter_id: str,
        title: str,
        draft: str = "",
        position: int | None = None,
    ) -> dict:
        with self._tx():
            self._mark()
            scene = self._insert_scene(project_id, chapter_id, title, draft, position)
            self._touch(project_id)
            return scene

    def rename_node(self, kind: str, node_id: str, title: str) -> dict:
        cleaned = _title(title)
        with self._tx():
            self._mark()
            if kind == "project":
                self._project_row(node_id)
                self._db.execute(
                    "UPDATE projects SET title=?, updated_at=? WHERE id=?",
                    (cleaned, _now(), node_id),
                )
                return self._project_row(node_id)
            if kind == "chapter":
                chapter = self._chapter_row(node_id)
                self._db.execute("UPDATE chapters SET title=? WHERE id=?", (cleaned, node_id))
                self._touch(chapter["project_id"])
                return self._chapter_row(node_id)
            if kind == "scene":
                scene = self._scene_row(node_id)
                self._db.execute("UPDATE scenes SET title=? WHERE id=?", (cleaned, node_id))
                self._touch(scene["project_id"])
                return self._scene_row(node_id)
            raise PasteItError("Rename a project, chapter, or scene")

    def move_scene(self, scene_id: str, chapter_id: str, position: int | None = None) -> dict:
        """Change chapter and order only. Audio paths stay as they are."""
        with self._tx():
            self._mark()
            scene = self._scene_row(scene_id)
            chapter = self._chapter_row(chapter_id)
            if chapter["project_id"] != scene["project_id"]:
                raise PasteItError("That chapter belongs to another project")
            audio = (
                scene["rendered_audio_path"],
                scene["timeline_path"],
                scene["ambient_bed_path"],
            )
            old_chapter = scene["chapter_id"]
            if old_chapter != chapter_id:
                self._db.execute(
                    "UPDATE scenes SET chapter_id=?, position=-1 WHERE id=?",
                    (chapter_id, scene_id),
                )
                self._rewrite_scenes(old_chapter, self._scene_ids(old_chapter))
            dest = [item for item in self._scene_ids(chapter_id) if item != scene_id]
            index = len(dest) if position is None else max(0, min(int(position), len(dest)))
            dest.insert(index, scene_id)
            self._rewrite_scenes(chapter_id, dest)
            self._touch(scene["project_id"])
            moved = self._scene_row(scene_id)
            if (
                moved["rendered_audio_path"],
                moved["timeline_path"],
                moved["ambient_bed_path"],
            ) != audio:
                raise PasteItError("Moving a scene changed its audio")
            return moved

    def reorder_chapters(self, project_id: str, chapter_ids: list[str]) -> dict:
        with self._tx():
            self._mark()
            current = self._chapter_ids(project_id)
            if len(chapter_ids) != len(set(chapter_ids)) or set(chapter_ids) != set(current):
                raise PasteItError("Chapter order must list each chapter once")
            for index, chapter_id in enumerate(chapter_ids):
                self._db.execute(
                    "UPDATE chapters SET position=? WHERE id=?",
                    (index, chapter_id),
                )
            self._touch(project_id)
        return self.list_tree(project_id)

    def delete_chapter(self, chapter_id: str) -> dict:
        with self._tx():
            self._mark()
            chapter = self._chapter_row(chapter_id)
            focus = self._focus_row()
            self._db.execute("DELETE FROM chapters WHERE id=?", (chapter_id,))
            for index, item_id in enumerate(self._chapter_ids(chapter["project_id"])):
                self._db.execute(
                    "UPDATE chapters SET position=? WHERE id=?",
                    (index, item_id),
                )
            if focus["chapter_id"] == chapter_id:
                self._set_focus(focus["project_id"], None, None)
            self._touch(chapter["project_id"])
            return {"deleted": chapter_id}

    def delete_scene(self, scene_id: str) -> dict:
        with self._tx():
            self._mark()
            scene = self._scene_row(scene_id)
            focus = self._focus_row()
            self._db.execute("DELETE FROM scenes WHERE id=?", (scene_id,))
            self._rewrite_scenes(scene["chapter_id"], self._scene_ids(scene["chapter_id"]))
            if focus["scene_id"] == scene_id:
                self._set_focus(focus["project_id"], focus["chapter_id"], None)
            self._touch(scene["project_id"])
            return {"deleted": scene_id}

    def get_scene(self, scene_id: str) -> dict:
        with self._tx():
            return self._scene_row(scene_id)

    def project_scenes(self, project_id: str) -> list[dict]:
        with self._tx():
            self._project_row(project_id)
            rows = self._db.execute(
                """
                SELECT scenes.* FROM scenes
                JOIN chapters ON chapters.id = scenes.chapter_id
                WHERE scenes.project_id=?
                ORDER BY chapters.position, scenes.position, scenes.id
                """,
                (project_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def write_draft(self, scene_id: str, text: str, revision: str | None = None, force: bool = False) -> dict:
        """Replace the draft. force skips the revision check.

        A stale revision is 409 and includes the current token so the
        caller can retry. Each successful write keeps a snapshot.
        """
        with self._tx():
            scene = self._scene_row(scene_id)
            if not force and revision != scene["revision"]:
                raise PasteItError(
                    "The scene changed since it was read",
                    409,
                    {"revision": scene["revision"]},
                )
            self._mark()
            return self._replace_draft(scene_id, text if text is not None else "")

    def replace_range(
        self,
        scene_id: str,
        text: str,
        revision: str | None = None,
        force: bool = False,
        start_line: int | None = None,
        end_line: int | None = None,
        start: int | None = None,
        end: int | None = None,
    ) -> dict:
        scene = self.get_scene(scene_id)
        draft = scene["draft"]
        if start is not None or end is not None:
            if start is None or end is None:
                raise PasteItError("A character span needs both start and end")
            if start < 0 or end < start or end > len(draft):
                raise PasteItError("That character span is outside the draft")
            updated = draft[:start] + (text or "") + draft[end:]
        else:
            if start_line is None or end_line is None:
                raise PasteItError("Say which lines or characters to replace")
            lines = draft.split("\n")
            if start_line < 1 or end_line < start_line or start_line > len(lines) + 1:
                raise PasteItError("That line span is outside the draft")
            replacement = (text or "").split("\n")
            # end_line is inclusive. A start past the last line appends.
            lines[start_line - 1 : end_line] = replacement
            updated = "\n".join(lines)
        return self.write_draft(scene_id, updated, revision=revision, force=force)

    def revert_draft(self, scene_id: str, revision: str | None = None) -> dict:
        with self._tx():
            scene = self._scene_row(scene_id)
            rows = self._db.execute(
                """
                SELECT revision, snapshot FROM scene_revisions
                WHERE scene_id=? ORDER BY id
                """,
                (scene_id,),
            ).fetchall()
            if not rows:
                raise PasteItError("Nothing to revert")
            snapshot: str | None = None
            if revision:
                for row in rows:
                    if row["revision"] == revision:
                        snapshot = row["snapshot"]
                        break
                if snapshot is None:
                    raise PasteItError("Unknown revision", 404)
            else:
                prior = None
                for row in rows:
                    if row["revision"] == scene["revision"]:
                        break
                    prior = row
                if prior is None:
                    raise PasteItError("Nothing to revert")
                snapshot = prior["snapshot"]
            self._mark()
            return self._replace_draft(scene_id, snapshot)

    def scene_revisions(self, scene_id: str) -> list[dict]:
        with self._tx():
            self._scene_row(scene_id)
            rows = self._db.execute(
                """
                SELECT revision, snapshot, created_at
                FROM scene_revisions
                WHERE scene_id=?
                ORDER BY id
                """,
                (scene_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def focus_scene(
        self,
        project_id: str | None = None,
        chapter_id: str | None = None,
        scene_id: str | None = None,
    ) -> dict:
        """Point the studio at a scene. A chapter focuses its first scene."""
        with self._tx():
            self._mark()
            if scene_id:
                scene = self._scene_row(scene_id)
                project_id = scene["project_id"]
                chapter_id = scene["chapter_id"]
            elif chapter_id:
                chapter = self._chapter_row(chapter_id)
                project_id = chapter["project_id"]
                scenes = self._scene_ids(chapter_id)
                scene_id = scenes[0] if scenes else None
            elif project_id:
                self._project_row(project_id)
                chapter_id, scene_id = self._first_scene(project_id)
            else:
                raise PasteItError("Say which project, chapter, or scene to open")
            self._set_focus(project_id, chapter_id, scene_id)
            return self._studio_state()

    def get_studio_state(self) -> dict:
        """Partial state: the open tree node. Player, cursor, and the GPU seat are still empty."""
        with self._tx():
            return self._studio_state()

    def import_file(
        self,
        path: Path,
        project_id: str | None = None,
        chapter_id: str | None = None,
        scene_id: str | None = None,
    ) -> dict:
        text, file = read_import_file(path)
        with self._tx():
            self._mark()
            if scene_id:
                scene = self._replace_draft(scene_id, text)
                self._set_focus(scene["project_id"], scene["chapter_id"], scene["id"])
                return {
                    "project_id": scene["project_id"],
                    "chapter_id": scene["chapter_id"],
                    "scene": scene,
                }
            if project_id is None:
                project = self._insert_project(_title(file.stem, fallback="Untitled"))
                project_id = project["id"]
                chapter = self._insert_chapter(project_id, "Chapter 1", None)
                chapter_id = chapter["id"]
            else:
                self._project_row(project_id)
                if chapter_id is None:
                    chapters = self._chapter_ids(project_id)
                    if chapters:
                        chapter_id = chapters[-1]
                    else:
                        chapter = self._insert_chapter(project_id, "Chapter 1", None)
                        chapter_id = chapter["id"]
                else:
                    chapter = self._chapter_row(chapter_id)
                    if chapter["project_id"] != project_id:
                        raise PasteItError("That chapter belongs to another project")
            scene = self._insert_scene(project_id, chapter_id, _title(file.stem, fallback="Untitled"), text, None)
            self._set_focus(project_id, chapter_id, scene["id"])
            self._touch(project_id)
            return {"project_id": project_id, "chapter_id": chapter_id, "scene": scene}

    def import_library(self, path: Path) -> dict:
        """Copy each old document into this store. The source folder is only read."""
        root = self._library_root(path)
        items: list[tuple[str, str, list]] = []
        for folder in sorted(root.iterdir(), key=lambda item: item.name):
            if not folder.is_dir():
                continue
            meta_path = folder / "meta.json"
            text_path = folder / "source.txt"
            if not meta_path.is_file() or not text_path.is_file():
                continue
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                raise PasteItError(f"Could not read {meta_path.name} in {folder.name}") from exc
            text = _read_utf8(text_path)
            roster: list = []
            roster_path = folder / "roster.json"
            if roster_path.is_file():
                try:
                    payload = json.loads(roster_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError as exc:
                    raise PasteItError(f"Could not read roster.json in {folder.name}") from exc
                roster = list(payload.get("characters") or [])
            title = _title(str(meta.get("title") or folder.name), fallback="Untitled")
            items.append((title, text, roster))
        if not items:
            raise PasteItError("That folder has no PasteIt documents", 404)
        created: list[str] = []
        with self._tx():
            self._mark()
            for title, text, roster in items:
                project = self._insert_project(title)
                chapter = self._insert_chapter(project["id"], "Chapter 1", None)
                self._insert_scene(project["id"], chapter["id"], title, text, None)
                for entry in roster:
                    if isinstance(entry, dict):
                        self._insert_character(project["id"], entry)
                created.append(project["id"])
            if created:
                focus = self._focus_row()
                if not focus["project_id"]:
                    chapter_id, scene_id = self._first_scene(created[0])
                    self._set_focus(created[0], chapter_id, scene_id)
        return {"projects": created}

    def set_lexicon(self, project_id: str, written: str, spoken: str) -> dict:
        word = (written or "").strip()
        if not word or any(char.isspace() for char in word):
            raise PasteItError("A lexicon entry is one whole word")
        respelling = (spoken or "").strip()
        if not respelling:
            raise PasteItError("A lexicon entry needs a spoken form")
        key = word.casefold()
        with self._tx():
            self._mark()
            self._project_row(project_id)
            existing = self._db.execute(
                "SELECT id FROM lexicon WHERE project_id=? AND written_key=?",
                (project_id, key),
            ).fetchone()
            if existing:
                self._db.execute(
                    "UPDATE lexicon SET written=?, spoken=? WHERE id=?",
                    (word, respelling, existing["id"]),
                )
                row_id = existing["id"]
            else:
                row_id = _new_id()
                self._db.execute(
                    "INSERT INTO lexicon (id, project_id, written, written_key, spoken) VALUES (?, ?, ?, ?, ?)",
                    (row_id, project_id, word, key, respelling),
                )
            self._touch(project_id)
            row = self._db.execute("SELECT * FROM lexicon WHERE id=?", (row_id,)).fetchone()
            return dict(row)

    def _insert_project(self, title: str, author: str = "", default_engine: str = "kokoro") -> dict:
        project_id = _new_id()
        now = _now()
        self._db.execute(
            """
            INSERT INTO projects (
                id, title, author, cover_path, default_engine,
                same_speaker_gap_ms, speaker_change_gap_ms, created_at, updated_at
            ) VALUES (?, ?, ?, '', ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                _title(title),
                author or "",
                _engine(default_engine),
                SAME_SPEAKER_GAP_MS,
                SPEAKER_CHANGE_GAP_MS,
                now,
                now,
            ),
        )
        return self._project_row(project_id)

    def _insert_chapter(self, project_id: str, title: str, position: int | None) -> dict:
        count = len(self._chapter_ids(project_id))
        index = count if position is None else max(0, min(int(position), count))
        self._db.execute(
            "UPDATE chapters SET position = position + 1 WHERE project_id=? AND position>=?",
            (project_id, index),
        )
        chapter_id = _new_id()
        self._db.execute(
            "INSERT INTO chapters (id, project_id, title, position) VALUES (?, ?, ?, ?)",
            (chapter_id, project_id, _title(title), index),
        )
        return self._chapter_row(chapter_id)

    def _insert_scene(
        self,
        project_id: str,
        chapter_id: str,
        title: str,
        draft: str,
        position: int | None,
    ) -> dict:
        chapter = self._chapter_row(chapter_id)
        if chapter["project_id"] != project_id:
            raise PasteItError("That chapter belongs to another project")
        count = len(self._scene_ids(chapter_id))
        index = count if position is None else max(0, min(int(position), count))
        self._db.execute(
            "UPDATE scenes SET position = position + 1 WHERE chapter_id=? AND position>=?",
            (chapter_id, index),
        )
        scene_id = _new_id()
        token = _new_id()
        self._db.execute(
            """
            INSERT INTO scenes (
                id, project_id, chapter_id, title, draft, position, revision
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (scene_id, project_id, chapter_id, _title(title), draft or "", index, token),
        )
        self._add_revision(scene_id, token, draft or "")
        return self._scene_row(scene_id)

    def _replace_draft(self, scene_id: str, text: str) -> dict:
        scene = self._scene_row(scene_id)
        if scene["draft"] == text:
            return scene
        token = _new_id()
        self._db.execute(
            "UPDATE scenes SET draft=?, revision=? WHERE id=?",
            (text, token, scene_id),
        )
        self._add_revision(scene_id, token, text)
        self._touch(scene["project_id"])
        return self._scene_row(scene_id)

    def _add_revision(self, scene_id: str, token: str, snapshot: str) -> None:
        self._db.execute(
            "INSERT INTO scene_revisions (scene_id, revision, snapshot, created_at) VALUES (?, ?, ?, ?)",
            (scene_id, token, snapshot, _now()),
        )

    def _insert_character(self, project_id: str, entry: dict) -> None:
        name = str(entry.get("name") or "").strip()
        if not name:
            return
        key = name.casefold()
        existing = self._db.execute(
            "SELECT id FROM characters WHERE project_id=? AND name_key=?",
            (project_id, key),
        ).fetchone()
        if existing:
            return
        count = self._db.execute(
            "SELECT COUNT(*) AS n FROM characters WHERE project_id=?",
            (project_id,),
        ).fetchone()["n"]
        engine = str(entry.get("engine") or "kokoro").strip().lower()
        if engine not in ENGINES:
            engine = "kokoro"
        self._db.execute(
            """
            INSERT INTO characters (
                id, project_id, name, name_key, color, engine, voice_id,
                reference_wav_path, delivery_instructions
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _new_id(),
                project_id,
                name,
                key,
                str(entry.get("color") or PALETTE[count % len(PALETTE)]),
                engine,
                str(entry.get("voice") or entry.get("voice_id") or ""),
                str(entry.get("reference_wav_path") or ""),
                str(entry.get("instructions") or entry.get("delivery_instructions") or ""),
            ),
        )

    def project(self, project_id: str) -> dict:
        with self._tx():
            return self._project_row(project_id)

    def characters(self, project_id: str) -> list[dict]:
        with self._tx():
            self._project_row(project_id)
            rows = self._db.execute(
                "SELECT * FROM characters WHERE project_id=? ORDER BY name_key",
                (project_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def lexicon_rows(self, project_id: str) -> list[dict]:
        with self._tx():
            self._project_row(project_id)
            rows = self._db.execute(
                "SELECT * FROM lexicon WHERE project_id=? ORDER BY written_key",
                (project_id,),
            ).fetchall()
            return [dict(row) for row in rows]

    def delete_lexicon(self, project_id: str, written: str) -> dict:
        key = (written or "").strip().casefold()
        if not key:
            raise PasteItError("A lexicon entry is one whole word")
        with self._tx():
            self._mark()
            self._project_row(project_id)
            self._db.execute(
                "DELETE FROM lexicon WHERE project_id=? AND written_key=?",
                (project_id, key),
            )
        return {"project_id": project_id, "written": written.strip(), "removed": True}

    def ensure_character(self, project_id: str, name: str) -> dict:
        """Give a new name the project engine and the next palette color."""
        if not (name or "").strip():
            raise PasteItError("A character needs a name")
        with self._tx():
            self._mark()
            project = self._project_row(project_id)
            existing = self._character_row(project_id, name)
            if existing:
                return existing
            self._insert_character(
                project_id,
                {"name": name, "engine": project["default_engine"]},
            )
            return self._character_row(project_id, name)

    def create_character(
        self,
        project_id: str,
        name: str,
        engine: str | None = None,
        voice_id: str = "",
        color: str = "",
        delivery_instructions: str = "",
        reference_wav_path: str = "",
    ) -> dict:
        if not (name or "").strip():
            raise PasteItError("A character needs a name")
        with self._tx():
            self._mark()
            project = self._project_row(project_id)
            if self._character_row(project_id, name):
                raise PasteItError("That character already exists")
            self._insert_character(
                project_id,
                {
                    "name": name,
                    "engine": engine or project["default_engine"],
                    "voice": voice_id,
                    "color": color,
                    "instructions": delivery_instructions,
                    "reference_wav_path": reference_wav_path,
                },
            )
            return self._character_row(project_id, name)

    def update_character(self, project_id: str, name: str, **fields) -> dict:
        with self._tx():
            self._mark()
            card = self._character_row(project_id, name)
            if card is None:
                raise PasteItError("Unknown character", 404)
            updates: dict[str, str] = {}
            if "engine" in fields and fields["engine"] is not None:
                updates["engine"] = _engine(str(fields["engine"]))
            if "voice_id" in fields and fields["voice_id"] is not None:
                updates["voice_id"] = str(fields["voice_id"])
            if "color" in fields and fields["color"]:
                updates["color"] = str(fields["color"])
            if "delivery_instructions" in fields and fields["delivery_instructions"] is not None:
                updates["delivery_instructions"] = str(fields["delivery_instructions"])
            if "reference_wav_path" in fields and fields["reference_wav_path"] is not None:
                updates["reference_wav_path"] = str(fields["reference_wav_path"])
            new_name = fields.get("name")
            if new_name and str(new_name).strip() and str(new_name).strip().casefold() != card["name_key"]:
                renamed = str(new_name).strip()
                updates["name"] = renamed
                updates["name_key"] = renamed.casefold()
                self._rename_speaker(project_id, card["name"], renamed)
            if updates:
                assignments = ", ".join(f"{column}=?" for column in updates)
                self._db.execute(
                    f"UPDATE characters SET {assignments} WHERE id=?",
                    (*updates.values(), card["id"]),
                )
            return self._character_row(project_id, updates.get("name") or card["name"])

    def delete_character(self, project_id: str, name: str) -> dict:
        with self._tx():
            self._mark()
            card = self._character_row(project_id, name)
            if card is None:
                raise PasteItError("Unknown character", 404)
            self._db.execute("DELETE FROM characters WHERE id=?", (card["id"],))
        return {"project_id": project_id, "name": name, "deleted": True}

    def merge_characters(self, project_id: str, source: str, target: str) -> dict:
        """Keep the target card and rewrite the source name in every scene."""
        with self._tx():
            self._mark()
            kept = self._character_row(project_id, target)
            if kept is None:
                raise PasteItError("Unknown character", 404)
            other = self._character_row(project_id, source)
            self._rename_speaker(project_id, source, kept["name"])
            if other and other["id"] != kept["id"]:
                self._db.execute("DELETE FROM characters WHERE id=?", (other["id"],))
            return self._character_row(project_id, kept["name"])

    def assign_voice(
        self,
        project_id: str,
        name: str,
        voice_id: str,
        engine: str | None = None,
        reference_wav_path: str | None = None,
    ) -> dict:
        """Point a character at a catalog voice, or at a baked reference clip."""
        fields: dict = {"voice_id": voice_id}
        if engine:
            fields["engine"] = engine
        if reference_wav_path is not None:
            fields["reference_wav_path"] = reference_wav_path
        return self.update_character(project_id, name, **fields)

    def set_ambient_bed(
        self,
        scene_id: str,
        *,
        path: str | None = None,
        duck_db: float | None = None,
        duck_release_ms: int | None = None,
        clear: bool = False,
    ) -> dict:
        """Attach or clear the bed, and store how far it ducks under speech."""
        with self._tx():
            self._mark()
            scene = self._scene_row(scene_id)
            updates: dict[str, object] = {}
            if clear:
                updates["ambient_bed_path"] = ""
            elif path is not None:
                updates["ambient_bed_path"] = str(path)
            if duck_db is not None:
                value = float(duck_db)
                if value < 0 or value > 24:
                    raise PasteItError("Duck stays between 0 and 24 dB")
                updates["duck_db"] = value
            if duck_release_ms is not None:
                release = int(duck_release_ms)
                if release < 20 or release > 2000:
                    raise PasteItError("The bed returns over 20 to 2000 ms")
                updates["duck_release_ms"] = release
            if updates:
                assignments = ", ".join(f"{column}=?" for column in updates)
                self._db.execute(
                    f"UPDATE scenes SET {assignments} WHERE id=?",
                    (*updates.values(), scene["id"]),
                )
                self._touch(scene["project_id"])
            return self._scene_row(scene_id)

    def set_scene_audio(self, scene_id: str, audio_path: str, timeline_path: str) -> dict:
        with self._tx():
            self._mark()
            self._scene_row(scene_id)
            self._db.execute(
                "UPDATE scenes SET rendered_audio_path=?, timeline_path=? WHERE id=?",
                (audio_path, timeline_path, scene_id),
            )
            return self._scene_row(scene_id)

    def _character_row(self, project_id: str, name: str) -> dict | None:
        key = (name or "").strip().casefold()
        if not key:
            return None
        row = self._db.execute(
            "SELECT * FROM characters WHERE project_id=? AND name_key=?",
            (project_id, key),
        ).fetchone()
        return dict(row) if row else None

    def _rename_speaker(self, project_id: str, source: str, target: str) -> None:
        word = (source or "").strip()
        if not word or word.casefold() == target.casefold():
            return
        pattern = re.compile(rf"\b{re.escape(word)}\b", re.IGNORECASE)
        rows = self._db.execute(
            "SELECT id, draft FROM scenes WHERE project_id=?",
            (project_id,),
        ).fetchall()
        for row in rows:
            updated = pattern.sub(target, row["draft"])
            if updated == row["draft"]:
                continue
            token = _new_id()
            self._db.execute(
                "UPDATE scenes SET draft=?, revision=? WHERE id=?",
                (updated, token, row["id"]),
            )
            self._add_revision(row["id"], token, updated)

    def _library_root(self, path: Path) -> Path:
        folder = Path(path).expanduser().resolve()
        if not folder.is_dir():
            raise PasteItError(f"Library not found: {folder}", 404)
        if self._looks_like_library(folder):
            return folder
        nested = folder / "library"
        if nested.is_dir() and self._looks_like_library(nested):
            return nested
        raise PasteItError("That folder has no PasteIt documents", 404)

    @staticmethod
    def _looks_like_library(folder: Path) -> bool:
        for child in folder.iterdir():
            if child.is_dir() and (child / "meta.json").is_file() and (child / "source.txt").is_file():
                return True
        return False

    def _project_row(self, project_id: str) -> dict:
        row = self._db.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
        if row is None:
            raise PasteItError("Unknown project", 404)
        return dict(row)

    def _chapter_row(self, chapter_id: str) -> dict:
        row = self._db.execute("SELECT * FROM chapters WHERE id=?", (chapter_id,)).fetchone()
        if row is None:
            raise PasteItError("Unknown chapter", 404)
        return dict(row)

    def _scene_row(self, scene_id: str) -> dict:
        row = self._db.execute("SELECT * FROM scenes WHERE id=?", (scene_id,)).fetchone()
        if row is None:
            raise PasteItError("Unknown scene", 404)
        return dict(row)

    def _chapter_ids(self, project_id: str) -> list[str]:
        self._project_row(project_id)
        rows = self._db.execute(
            "SELECT id FROM chapters WHERE project_id=? ORDER BY position, id",
            (project_id,),
        ).fetchall()
        return [row["id"] for row in rows]

    def _chapter_rows(self, project_id: str) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM chapters WHERE project_id=? ORDER BY position, id",
            (project_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def _scene_ids(self, chapter_id: str) -> list[str]:
        rows = self._db.execute(
            "SELECT id FROM scenes WHERE chapter_id=? AND position>=0 ORDER BY position, id",
            (chapter_id,),
        ).fetchall()
        return [row["id"] for row in rows]

    def _scene_rows(self, chapter_id: str) -> list[dict]:
        rows = self._db.execute(
            "SELECT * FROM scenes WHERE chapter_id=? ORDER BY position, id",
            (chapter_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def _rewrite_scenes(self, chapter_id: str, scene_ids: list[str]) -> None:
        for index, scene_id in enumerate(scene_ids):
            self._db.execute(
                "UPDATE scenes SET chapter_id=?, position=? WHERE id=?",
                (chapter_id, index, scene_id),
            )

    def _first_scene(self, project_id: str) -> tuple[str | None, str | None]:
        chapters = self._chapter_ids(project_id)
        if not chapters:
            return None, None
        scenes = self._scene_ids(chapters[0])
        return chapters[0], (scenes[0] if scenes else None)

    def _focus_row(self) -> dict:
        row = self._db.execute("SELECT * FROM focus WHERE id=1").fetchone()
        return dict(row)

    def _set_focus(self, project_id: str | None, chapter_id: str | None, scene_id: str | None) -> None:
        self._db.execute(
            "UPDATE focus SET project_id=?, chapter_id=?, scene_id=? WHERE id=1",
            (project_id, chapter_id, scene_id),
        )

    def _studio_state(self) -> dict:
        focus = self._focus_row()
        if focus["project_id"]:
            prow = self._db.execute("SELECT id FROM projects WHERE id=?", (focus["project_id"],)).fetchone()
            if prow is None:
                focus["project_id"] = None
                focus["chapter_id"] = None
                focus["scene_id"] = None
        if not focus["project_id"]:
            latest = self._db.execute("SELECT id FROM projects ORDER BY updated_at DESC LIMIT 1").fetchone()
            if latest:
                project_id = latest["id"]
                chapter_id, scene_id = self._first_scene(project_id)
                self._set_focus(project_id, chapter_id, scene_id)
                focus = self._focus_row()

        title = "Untitled scene"
        if focus["scene_id"]:
            row = self._db.execute(
                "SELECT title FROM scenes WHERE id=?",
                (focus["scene_id"],),
            ).fetchone()
            if row is not None:
                title = row["title"]
            elif focus["project_id"]:
                chapter_id, scene_id = self._first_scene(focus["project_id"])
                self._set_focus(focus["project_id"], chapter_id, scene_id)
                focus = self._focus_row()
                if focus["scene_id"]:
                    srow = self._db.execute("SELECT title FROM scenes WHERE id=?", (focus["scene_id"],)).fetchone()
                    if srow is not None:
                        title = srow["title"]
        return {
            "project_id": focus["project_id"],
            "chapter_id": focus["chapter_id"],
            "scene_id": focus["scene_id"],
            "scene_title": title,
            "mode": focus["mode"],
            "cursor": None,
            "selection": None,
            "player": None,
            "model": None,
            "queue": 0,
        }

    def _touch(self, project_id: str) -> None:
        self._db.execute(
            "UPDATE projects SET updated_at=? WHERE id=?",
            (_now(), project_id),
        )
