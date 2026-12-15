"""Timeline and word/sentence alignment for audio playback synchronization.

Each segment is a spoken turn plus the silence that leads it. Times
are seconds into the joined scene file. char_start and char_end point
back into the manuscript so follow-along can highlight the right line.
The JSON is written via a temp file and replace(), so a crash mid-save
does not leave a half-written timeline.
"""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from pasteit.audio import wav_duration
from pasteit.parser import DialogueSegment

log = logging.getLogger("pasteit.timeline")


@dataclass
class TimelineSegment:
    index: int
    speaker: str
    text: str
    start: float
    end: float
    duration: float
    char_start: int = 0
    char_end: int = 0
    line: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> TimelineSegment:
        return cls(
            index=int(data.get("index", 0)),
            speaker=str(data.get("speaker", "Narrator")),
            text=str(data.get("text", "")),
            start=round(float(data.get("start", 0.0)), 3),
            end=round(float(data.get("end", 0.0)), 3),
            duration=round(float(data.get("duration", 0.0)), 3),
            char_start=int(data.get("char_start", 0)),
            char_end=int(data.get("char_end", 0)),
            line=int(data.get("line", 0)),
        )


@dataclass
class AudioTimeline:
    total_duration: float
    segments: list[TimelineSegment]

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_duration": round(self.total_duration, 3),
            "segments": [s.to_dict() for s in self.segments],
        }

    def save(self, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        temp = dest.with_suffix(".json.tmp")
        temp.write_text(json.dumps(self.to_dict(), indent=2) + "\n", encoding="utf-8")
        temp.replace(dest)

    @classmethod
    def load(cls, path: Path) -> AudioTimeline | None:
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            segments = [TimelineSegment.from_dict(item) for item in data.get("segments", [])]
            return cls(
                total_duration=float(data.get("total_duration", 0.0)),
                segments=segments,
            )
        except Exception:
            log.exception("Failed to load timeline from %s", path)
            return None

    def find_segment_at_time(self, time_seconds: float) -> TimelineSegment | None:
        """Binary/linear search for the active segment at a given playback timestamp."""
        if not self.segments or time_seconds < 0:
            return None
        for seg in self.segments:
            if seg.start <= time_seconds <= seg.end:
                return seg
            # If in the small gap between segments, associate with the next segment
            if time_seconds < seg.start:
                return seg
        return self.segments[-1] if time_seconds <= self.total_duration + 0.5 else None

    def find_segment_at_char(self, char_offset: int) -> TimelineSegment | None:
        """Find the segment containing a given character offset in the source text."""
        for seg in self.segments:
            if seg.char_start <= char_offset <= seg.char_end:
                return seg
        return None


def build_timeline(
    items: list[tuple[DialogueSegment, Path, int]],
    source_text: str = "",
) -> AudioTimeline:
    """Build an alignment timeline from ordered (segment, wav_path, gap_ms) entries.

    gap_ms is the leading pause in milliseconds before this WAV chunk.
    """
    timeline_segments: list[TimelineSegment] = []
    current_time = 0.0
    search_cursor = 0

    for idx, (seg, wav_path, gap_ms) in enumerate(items):
        if idx > 0 and gap_ms > 0:
            current_time += gap_ms / 1000.0

        dur = wav_duration(wav_path) if wav_path.is_file() else 0.0
        start_time = current_time
        end_time = start_time + dur
        current_time = end_time

        # Calculate character offsets in source text if provided
        char_start = 0
        char_end = 0
        if source_text and seg.text:
            pos = source_text.find(seg.text, search_cursor)
            if pos != -1:
                char_start = pos
                char_end = pos + len(seg.text)
                search_cursor = char_end

        timeline_segments.append(
            TimelineSegment(
                index=idx,
                speaker=seg.speaker,
                text=seg.text,
                start=round(start_time, 3),
                end=round(end_time, 3),
                duration=round(dur, 3),
                char_start=char_start,
                char_end=char_end,
                line=int(getattr(seg, "line", 0) or 0),
            )
        )

    return AudioTimeline(
        total_duration=round(current_time, 3),
        segments=timeline_segments,
    )
