"""Speak a highlight into cache/previews. The scene file and cache/lines stay put.

A selection is planned with the same roster and lexicon as a render.
Chunks already in the line cache are reused. New audio is written only
to the preview cache. PreviewGate bumps a generation when a render or
a newer Speak starts, and a job that notices a newer token stops
before it plays.
"""

from __future__ import annotations

import hashlib
import threading
import uuid
from pathlib import Path

from pasteit.audio import join_scene_wav
from pasteit.cache import AudioCache
from pasteit.errors import PasteItError
from pasteit.parser import DEFAULT_NARRATOR, classify_lines, parse_script
from pasteit.render import plan_text
from pasteit.store import Store

_KEY_RE_TEXT = "0123456789abcdef"


class PreviewGate:
    """A new render or a new Speak retires the preview that has not started a sentence."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._generation = 0

    def cancel(self) -> int:
        with self._lock:
            self._generation += 1
            return self._generation

    def token(self) -> int:
        with self._lock:
            return self._generation


def speak_selection(
    store: Store,
    scene_id: str,
    text: str,
    line: int,
    line_cache: AudioCache,
    preview_cache: AudioCache,
    speak,
    *,
    loop: bool = False,
    publish=None,
    join=join_scene_wav,
    gate: PreviewGate | None = None,
    token: int | None = None,
) -> dict:
    """Speak the highlight. Reuse line-cache hits. Write misses only to previews.

    token is the PreviewGate generation captured when the job started.
    A newer Speak or render bumps that generation and this job stops.
    """
    scene = store.get_scene(scene_id)
    before = scene.get("rendered_audio_path") or ""
    draft = _selection_draft(scene["draft"], text, line)
    chunks = plan_text(store, scene["project_id"], draft, line_cache)
    if not chunks:
        raise PasteItError("There is nothing in the selection to speak")
    spoken = 0
    for chunk in chunks:
        _check(gate, token)
        if line_cache.has(chunk.key):
            continue
        if preview_cache.has(chunk.key):
            continue
        audio = speak(chunk)
        _check(gate, token)
        preview_cache.put_bytes(chunk.key, audio)
        spoken += 1
    if len(chunks) == 1:
        chunk = chunks[0]
        cache = line_cache if line_cache.has(chunk.key) else preview_cache
        url = _url(cache, chunk.key)
        kind = "lines" if cache is line_cache else "previews"
    else:
        key = _stitch_key(chunks)
        dest = preview_cache.path_for(key)
        if not preview_cache.has(key):
            _check(gate, token)
            pieces = [(_path_for(chunk, line_cache, preview_cache), chunk.gap_ms) for chunk in chunks]
            join(pieces, dest)
        url = f"/api/audio/previews/{key}"
        kind = "previews"
    after = store.get_scene(scene_id).get("rendered_audio_path") or ""
    if after != before:
        raise PasteItError("A preview must not change the scene file")
    result = {
        "scene_id": scene_id,
        "url": url,
        "kind": kind,
        "spoken": spoken,
        "loop": loop,
        "chunks": len(chunks),
    }
    _emit(publish, {**result, "status": "done"})
    return result


def start_selection(
    store: Store,
    scene_id: str,
    text: str,
    line: int,
    line_cache: AudioCache,
    preview_cache: AudioCache,
    speak,
    *,
    loop: bool = False,
    publish=None,
    join=join_scene_wav,
    gate: PreviewGate | None = None,
) -> str:
    job_id = uuid.uuid4().hex[:12]
    token = None if gate is None else gate.token()

    def _run() -> None:
        try:
            _emit(publish, {"job_id": job_id, "status": "running", "scene_id": scene_id, "loop": loop})
            result = speak_selection(
                store,
                scene_id,
                text,
                line,
                line_cache,
                preview_cache,
                speak,
                loop=loop,
                publish=None,
                join=join,
                gate=gate,
                token=token,
            )
            _emit(publish, {**result, "job_id": job_id, "status": "done"})
        except PasteItError as exc:
            if str(exc) == "Speech cancelled":
                _emit(publish, {"job_id": job_id, "status": "cancelled", "scene_id": scene_id})
                return
            _emit(publish, {"job_id": job_id, "status": "error", "detail": str(exc), "scene_id": scene_id})
        except Exception as exc:
            _emit(publish, {"job_id": job_id, "status": "error", "detail": str(exc), "scene_id": scene_id})

    threading.Thread(target=_run, name=f"preview-{job_id}", daemon=True).start()
    return job_id


def _selection_draft(scene_draft: str, text: str, line: int) -> str:
    snippet = (text or "").strip()
    if not snippet:
        raise PasteItError("Select something to speak")
    if _has_cue(snippet):
        return snippet
    speaker = _speaker_at(scene_draft, line)
    return f"{speaker}: {snippet}"


def _has_cue(text: str) -> bool:
    segments = parse_script(text)
    speakers = {segment.speaker for segment in segments if segment.text.strip()}
    if speakers - {DEFAULT_NARRATOR}:
        return True
    head = text.strip().splitlines()[0] if text.strip() else ""
    return ":" in head.split(" ", 1)[0] or head.endswith(":")


def _speaker_at(draft: str, line: int) -> str:
    roles = {row["line"]: row for row in classify_lines(draft)}
    cursor = line if line and line > 0 else 1
    while cursor >= 1:
        row = roles.get(cursor)
        if row and row.get("speaker") and not row.get("silent"):
            return row["speaker"]
        cursor -= 1
    return DEFAULT_NARRATOR


def _path_for(chunk, line_cache: AudioCache, preview_cache: AudioCache) -> Path:
    if line_cache.has(chunk.key):
        return line_cache.path_for(chunk.key)
    return preview_cache.path_for(chunk.key)


def _stitch_key(chunks) -> str:
    payload = "|".join(f"{chunk.key}:{chunk.gap_ms}" for chunk in chunks)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def _url(cache: AudioCache, key: str) -> str:
    kind = "lines" if cache.cache_dir.name == "lines" else "previews"
    return f"/api/audio/{kind}/{key}"


def _check(gate: PreviewGate | None, token: int | None) -> None:
    if gate is None or token is None:
        return
    if gate.token() != token:
        raise PasteItError("Speech cancelled")


def _emit(publish, event: dict) -> None:
    if publish is None:
        return
    try:
        publish({"type": "preview", **event})
    except Exception:
        return


def safe_cache_file(cache: AudioCache, key: str) -> Path:
    if len(key) != 32 or any(char not in _KEY_RE_TEXT for char in key):
        raise PasteItError("Unknown audio", 404)
    path = cache.path_for(key).resolve()
    root = cache.cache_dir.resolve()
    if root not in path.parents or not path.is_file():
        raise PasteItError("Unknown audio", 404)
    return path
