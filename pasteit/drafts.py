"""Read a scene the way the editor and the companion tools see it.

paint_lines is the gutter: a color per speaker and filled or hollow
for whether that line's chunks are already on disk. read_scene adds
the draft, the revision token, neighbor scenes, the bed, and the timeline.
"""

from __future__ import annotations

import json
from pathlib import Path

from pasteit.errors import PasteItError
from pasteit.parser import DEFAULT_NARRATOR, classify_lines, parse_script
from pasteit.store import PALETTE, Store

_NARRATOR_COLOR = "#c4b8a5"


def color_for_speakers(store: Store, project_id: str | None, names: list[str]) -> dict[str, str]:
    roster: dict[str, str] = {}
    if project_id:
        for card in store.characters(project_id):
            roster[card["name_key"]] = card["color"]
    assigned: dict[str, str] = {}
    used = 0
    colors: dict[str, str] = {}
    for name in names:
        key = name.casefold()
        if key in colors:
            continue
        if key in roster:
            colors[key] = roster[key]
            continue
        if key == DEFAULT_NARRATOR.casefold():
            colors[key] = _NARRATOR_COLOR
            continue
        if key not in assigned:
            assigned[key] = PALETTE[used % len(PALETTE)]
            used += 1
        colors[key] = assigned[key]
    return colors


def paint_lines(store: Store, project_id: str | None, text: str, cache=None) -> list[dict]:
    from pasteit.render import line_marks

    classified = classify_lines(text)
    names = [row["speaker"] for row in classified if row["speaker"]]
    colors = color_for_speakers(store, project_id, names)
    marks = line_marks(store, project_id, text, cache)
    painted = []
    for row in classified:
        speaker = row["speaker"]
        silent = row["silent"] or not speaker
        color = None if silent else colors.get(speaker.casefold())
        state = None if silent else marks.get(row["line"], "hollow")
        painted.append({**row, "color": color, "cache": state})
    return painted


def read_scene(store: Store, scene_id: str, cache=None) -> dict:
    scene = store.get_scene(scene_id)
    lines = paint_lines(store, scene["project_id"], scene["draft"], cache)
    numbered = [
        {"n": index, "text": text}
        for index, text in enumerate(scene["draft"].split("\n"), start=1)
    ]
    turns = []
    for segment in parse_script(scene["draft"]):
        item = segment.to_dict()
        item["cache"] = "hollow"
        turns.append(item)
    project = store.project(scene["project_id"])
    ordered = [row["id"] for row in store.project_scenes(scene["project_id"])]
    index = ordered.index(scene["id"]) if scene["id"] in ordered else -1
    previous_id = ordered[index - 1] if index > 0 else None
    next_id = ordered[index + 1] if index >= 0 and index + 1 < len(ordered) else None
    tree = store.list_tree(scene["project_id"])
    chapter_ids = [chapter["id"] for chapter in tree["chapters"]]
    chapter_index = chapter_ids.index(scene["chapter_id"]) if scene["chapter_id"] in chapter_ids else -1
    timeline = _timeline(scene.get("timeline_path") or "")
    bed = scene.get("ambient_bed_path") or ""
    duration = None
    if timeline and timeline.get("total_duration") is not None:
        duration = int(round(float(timeline["total_duration"]) * 1000))
    return {
        "scene_id": scene["id"],
        "project_id": scene["project_id"],
        "chapter_id": scene["chapter_id"],
        "title": scene["title"],
        "project_title": project["title"],
        "draft": scene["draft"],
        "revision": scene["revision"],
        "lines": numbered,
        "roles": lines,
        "turns": turns,
        "duration_ms": duration,
        "audio_url": f"/api/scenes/{scene['id']}/audio" if scene.get("rendered_audio_path") else None,
        "timeline": timeline,
        "previous_scene_id": previous_id,
        "next_scene_id": next_id,
        "previous_chapter_id": chapter_ids[chapter_index - 1] if chapter_index > 0 else None,
        "next_chapter_id": chapter_ids[chapter_index + 1] if chapter_index >= 0 and chapter_index + 1 < len(chapter_ids) else None,
        "bed_url": f"/api/scenes/{scene['id']}/bed/audio" if bed else None,
        "duck_db": scene.get("duck_db") if scene.get("duck_db") is not None else 6,
        "duck_release_ms": scene.get("duck_release_ms") or 200,
    }


def _timeline(path: str) -> dict | None:
    file = Path(path)
    if not path or not file.is_file():
        return None
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def search_project(store: Store, project_id: str, query: str) -> dict:
    needle = (query or "").strip()
    if not needle:
        raise PasteItError("Say what to search for")
    folded = needle.casefold()
    hits = []
    for scene in store.project_scenes(project_id):
        roles = {row["line"]: row for row in classify_lines(scene["draft"])}
        for number, text in enumerate(scene["draft"].split("\n"), start=1):
            speaker = (roles.get(number) or {}).get("speaker") or ""
            if folded in text.casefold() or (speaker and folded == speaker.casefold()):
                hits.append(
                    {
                        "scene_id": scene["id"],
                        "title": scene["title"],
                        "line": number,
                        "text": text,
                        "speaker": speaker or None,
                    }
                )
    return {"project_id": project_id, "query": needle, "hits": hits}
