"""Plan a scene, speak the lines that are not cached, and write one 48 kHz WAV."""

from __future__ import annotations

import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from pasteit.audio import join_scene_wav
from pasteit.cache import AudioCache, compute_chunk_key
from pasteit.errors import PasteItError
from pasteit.lexicon import apply_lexicon
from pasteit.parser import DialogueSegment, _is_silent_line, parse_script
from pasteit.store import SAME_SPEAKER_GAP_MS, SPEAKER_CHANGE_GAP_MS, Store
from pasteit.textutil import chunk_text, markdown_to_speech
from pasteit.timeline import build_timeline
from pasteit.voice_catalog import DEFAULT_CHATTERBOX_VOICE, DEFAULT_KOKORO_VOICE, DEFAULT_VOX_VOICE

_PAREN_RE = re.compile(r"\([^)]*\)")
_TAG_RE = re.compile(r"\[(laugh|chuckle|cough|sigh|giggle)\]", re.IGNORECASE)

MODELS = {
    "kokoro": "hexgrad/Kokoro-82M",
    "voxcpm2": "openbmb/VoxCPM2",
    "chatterbox": "ResembleAI/chatterbox-turbo",
}
VOICES = {
    "kokoro": DEFAULT_KOKORO_VOICE,
    "voxcpm2": DEFAULT_VOX_VOICE,
    "chatterbox": DEFAULT_CHATTERBOX_VOICE,
}
# Chatterbox Turbo accepts 1200 characters, but a cloned voice slurs once a
# request runs past a few sentences. chunk_text may run to twice this number.
LIMITS = {"kokoro": 500, "voxcpm2": 500, "chatterbox": 120}


@dataclass
class PlannedChunk:
    """One speakable piece: who says it, which engine, and its cache key.

    manuscript is the editor text. spoken is what the model hears
    after the lexicon and after parenthetical notes are stripped.
    gap_ms is the pause inserted before this piece.
    """
    speaker: str
    manuscript: str
    spoken: str
    engine: str
    model: str
    voice: str
    instructions: str
    reference: str
    key: str
    gap_ms: int
    line_start: int
    line_end: int
    keys: list[str] = field(default_factory=list)

    def request(self) -> dict:
        extra: dict[str, str] = {}
        if self.engine == "voxcpm2" and self.instructions:
            extra["instructions"] = self.instructions
        if self.reference:
            extra["reference_wav_path"] = self.reference
        return extra


def plan_text(store: Store, project_id: str, draft: str, cache: AudioCache) -> list[PlannedChunk]:
    """Plan an arbitrary snippet with the project's roster and lexicon."""
    return _plan(store, store.project(project_id), draft, cache)


def plan_scene(
    store: Store,
    scene_id: str,
    cache: AudioCache,
    *,
    ensure: bool = False,
) -> list[PlannedChunk]:
    """Turns in script order. Creating missing cards is optional so a paint can stay read-only."""
    scene = store.get_scene(scene_id)
    project = store.project(scene["project_id"])
    if ensure:
        _ensure_cards(store, project, scene["draft"])
    return _plan(store, project, scene["draft"], cache)


def line_marks(store: Store, project_id: str | None, text: str, cache: AudioCache | None) -> dict[int, str]:
    """filled when every chunk for that line is on disk, otherwise hollow."""
    if not project_id or cache is None:
        return {}
    project = store.project(project_id)
    chunks = _plan(store, project, text, cache)
    by_line: dict[int, list[PlannedChunk]] = {}
    for chunk in chunks:
        for line in range(chunk.line_start, chunk.line_end + 1):
            by_line.setdefault(line, []).append(chunk)
    marks: dict[int, str] = {}
    for line, group in by_line.items():
        marks[line] = "filled" if all(cache.has(chunk.key) for chunk in group) else "hollow"
    return marks


def render_scene(
    store: Store,
    scene_id: str,
    cache: AudioCache,
    speak,
    dest_wav: Path,
    dest_timeline: Path,
    *,
    resident: str | None = None,
    publish=None,
    join=join_scene_wav,
) -> dict:
    """Speak missing chunks, then write the scene file. A failed join leaves cache/lines alone."""
    chunks = plan_scene(store, scene_id, cache, ensure=True)
    if not chunks:
        raise PasteItError("This scene has nothing to speak")
    pending = [chunk for chunk in chunks if not cache.has(chunk.key)]
    ordered = _engine_order(pending, resident)
    scene = store.get_scene(scene_id)
    for chunk in ordered:
        _emit(publish, scene_id, chunk.line_start, _hollow_count(chunks, cache), True)
        if cache.has(chunk.key):
            continue
        audio = speak(chunk)
        cache.put_bytes(chunk.key, audio)
    pieces = [(cache.path_for(chunk.key), chunk.gap_ms) for chunk in chunks]
    partial = dest_wav.with_suffix(".partial.wav")
    try:
        join(pieces, partial)
        if not partial.is_file():
            raise PasteItError("The scene file was not written")
        dest_wav.parent.mkdir(parents=True, exist_ok=True)
        partial.replace(dest_wav)
        items = [
            (
                DialogueSegment(
                    speaker=chunk.speaker,
                    text=chunk.manuscript,
                    index=index,
                    line=chunk.line_start,
                ),
                cache.path_for(chunk.key),
                chunk.gap_ms,
            )
            for index, chunk in enumerate(chunks)
        ]
        build_timeline(items, scene["draft"]).save(dest_timeline)
        store.set_scene_audio(scene_id, str(dest_wav), str(dest_timeline))
    except Exception:
        partial.unlink(missing_ok=True)
        raise
    finally:
        _emit(publish, scene_id, None, 0, False)
    return {"scene_id": scene_id, "chunks": len(chunks), "spoken": len(ordered)}


def start_render(
    store: Store,
    scene_id: str,
    cache: AudioCache,
    speak,
    dest_wav: Path,
    dest_timeline: Path,
    *,
    resident: str | None = None,
    publish=None,
    join=join_scene_wav,
) -> str:
    """Return a job id immediately. The render continues on a background thread."""
    job_id = uuid.uuid4().hex[:12]

    def _run() -> None:
        try:
            render_scene(
                store,
                scene_id,
                cache,
                speak,
                dest_wav,
                dest_timeline,
                resident=resident,
                publish=publish,
                join=join,
            )
            _emit(publish, scene_id, None, 0, False, status="done", job_id=job_id)
        except Exception as exc:
            _emit(publish, scene_id, None, 0, False, status="error", detail=str(exc), job_id=job_id)

    threading.Thread(target=_run, name=f"render-{job_id}", daemon=True).start()
    return job_id


def _speakable(draft: str) -> str:
    """Markdown marks, headings, transitions, and note-only lines are not spoken."""
    cleaned = markdown_to_speech(draft or "")
    kept: list[str] = []
    for line in cleaned.split("\n"):
        stripped = line.strip()
        if _is_silent_line(stripped) or (stripped.startswith("(") and stripped.endswith(")")):
            kept.append("")
        else:
            kept.append(line)
    return "\n".join(kept)


def _plan(store: Store, project: dict, draft: str, cache: AudioCache) -> list[PlannedChunk]:
    """Walk the script in order and attach a voice card to each turn.

    The first chunk of a scene has no leading pause. A later chunk by
    the same speaker uses the short gap. A speaker change uses the long
    one. The cache key includes the reference file, so a re-baked voice
    misses and must be spoken again.
    """
    draft = _speakable(draft)
    cards = {card["name_key"]: card for card in store.characters(project["id"])}
    rows = [(row["written"], row["spoken"]) for row in store.lexicon_rows(project["id"])]
    same = int(project.get("same_speaker_gap_ms") or SAME_SPEAKER_GAP_MS)
    change = int(project.get("speaker_change_gap_ms") or SPEAKER_CHANGE_GAP_MS)
    default_engine = project.get("default_engine") or "kokoro"
    chunks: list[PlannedChunk] = []
    previous: str | None = None
    cursor = 0
    for segment in parse_script(draft):
        spoken_body, _notes = _without_notes(segment.text)
        if not spoken_body or _is_silent_line(spoken_body) or _is_silent_line(segment.text.strip()):
            continue
        spoken = apply_lexicon(spoken_body, rows).strip()
        if not spoken:
            continue
        line = _line_at(draft, segment.text, cursor)
        if line is None:
            line = _line_at(draft, spoken_body, cursor) or 1
        else:
            cursor = _advance(draft, segment.text, cursor)
        card = cards.get(segment.speaker.casefold())
        engine = (card or {}).get("engine") or default_engine
        voice = (card or {}).get("voice_id") or VOICES.get(engine, DEFAULT_KOKORO_VOICE)
        reference = (card or {}).get("reference_wav_path") or ""
        instructions = _instructions(engine, segment.emotion, (card or {}).get("delivery_instructions") or "", spoken)
        model = MODELS.get(engine, "")
        parts = chunk_text(spoken, target=LIMITS.get(engine, 500)) or [spoken]
        for index, part in enumerate(parts):
            if previous is None and index == 0:
                gap = 0
            elif index > 0 or previous == segment.speaker:
                gap = same
            else:
                gap = change
            speech = {
                "engine": engine,
                "model": model,
                "voice": voice,
                "instructions": instructions,
                "reference_wav_path": reference,
            }
            key = compute_chunk_key(part, speech)
            chunks.append(
                PlannedChunk(
                    speaker=segment.speaker,
                    manuscript=segment.text,
                    spoken=part,
                    engine=engine,
                    model=model,
                    voice=voice,
                    instructions=instructions,
                    reference=reference,
                    key=key,
                    gap_ms=gap,
                    line_start=line,
                    line_end=line,
                )
            )
        previous = segment.speaker
    return chunks


def _ensure_cards(store: Store, project: dict, draft: str) -> None:
    names: list[str] = []
    for segment in parse_script(_speakable(draft)):
        spoken, _notes = _without_notes(segment.text)
        if spoken and not _is_silent_line(spoken) and not _is_silent_line(segment.text.strip()):
            if segment.speaker not in names:
                names.append(segment.speaker)
    for name in names:
        store.ensure_character(project["id"], name)


def _instructions(engine: str, emotion: str, card: str, spoken: str) -> str:
    if engine == "kokoro":
        return ""
    if engine == "voxcpm2":
        return ", ".join(part.strip() for part in (emotion, card) if part and part.strip())
    tags = []
    seen: set[str] = set()
    for match in _TAG_RE.finditer(spoken):
        tag = match.group(0).lower()
        if tag not in seen:
            seen.add(tag)
            tags.append(tag)
    return " ".join(tags)


def _without_notes(text: str) -> tuple[str, str]:
    notes = " ".join(part.strip("() ") for part in _PAREN_RE.findall(text or ""))
    spoken = _PAREN_RE.sub(" ", text or "")
    spoken = re.sub(r"\s+", " ", spoken).strip()
    return spoken, notes.strip()


def _line_at(draft: str, snippet: str, cursor: int) -> int | None:
    pos = draft.find(snippet, cursor)
    if pos < 0:
        return None
    return draft.count("\n", 0, pos) + 1


def _advance(draft: str, snippet: str, cursor: int) -> int:
    pos = draft.find(snippet, cursor)
    if pos < 0:
        return cursor
    return pos + len(snippet)


def _engine_order(chunks: list[PlannedChunk], resident: str | None) -> list[PlannedChunk]:
    """Speak the loaded engine first, then each other engine once.

    Switching models is the expensive step, so all of one engine's
    misses are done before the seat loads the next model.
    """
    engines: list[str] = []
    if resident and any(chunk.engine == resident for chunk in chunks):
        engines.append(resident)
    for chunk in chunks:
        if chunk.engine not in engines:
            engines.append(chunk.engine)
    ordered: list[PlannedChunk] = []
    for engine in engines:
        ordered.extend(chunk for chunk in chunks if chunk.engine == engine)
    return ordered


def _hollow_count(chunks: list[PlannedChunk], cache: AudioCache) -> int:
    lines: dict[int, list[PlannedChunk]] = {}
    for chunk in chunks:
        lines.setdefault(chunk.line_start, []).append(chunk)
    return sum(1 for group in lines.values() if any(not cache.has(chunk.key) for chunk in group))


def _emit(publish, scene_id: str, line: int | None, queue: int, active: bool, **extra) -> None:
    if publish is None:
        return
    try:
        publish(
            {
                "type": "render",
                "scene_id": scene_id,
                "line": line,
                "queue": queue,
                "active": active,
                **extra,
            }
        )
    except Exception:
        return
