"""Script and dialogue parser for multi-speaker synthesis.

Four cue styles, checked in this order on each line:

1. Bracket tags: [John (angry)]: Get out.
2. Inline cues: John: Get out. URLs and words like "Note" are ignored.
3. Screenplay cues: an ALL-CAPS name on its own line, then the dialogue.
4. Prose: "Get out," John whispered. Turn this off for a plain document.

Anything else is Narrator. Adjacent turns by the same speaker and
emotion are joined so the model hears a paragraph, not a burst per line.
Scene headings (INT. / EXT.) and transitions (CUT TO:) are silent.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any

DEFAULT_NARRATOR = "Narrator"

# Regex for bracketed tag: [Speaker Name] or [Speaker Name (emotion)]: Dialogue
_BRACKET_TAG_RE = re.compile(
    r"^\[\s*([A-Za-z0-9 _'\-]+?)(?:\s*\(([^)]+)\))?\s*\]\s*[:\-]?\s*(.*)$",
    re.MULTILINE,
)

# Regex for uppercase screenplay cue: CHARACTER or CHARACTER (parenthetical) on a line by itself
_SCREENPLAY_CUE_RE = re.compile(
    r"^([A-Z0-9 _'\-]{2,40})(?:\s*\(([^)]+)\))?\s*$",
)

# Regex for inline script cue: CHARACTER: Dialogue or CHARACTER (emotion): Dialogue
_INLINE_CUE_RE = re.compile(
    r"^([A-Za-z0-9 _'\-]{2,30})(?:\s*\(([^)]+)\))?\s*:\s*(.+)$",
)

# Regex for dialogue attribution in standard prose: "dialogue," said John. or John whispered, "dialogue."
_SPEECH_VERBS = (
    "said|asked|shouted|whispered|screamed|yelled|murmured|muttered|cried|replied|"
    "answered|gasped|growled|snapped|breathed|hissed|laughed|chuckled|sighed|demanded|"
    "inquired|called|echoed|begged|pleaded|stammered|stuttered|barked|roared"
)

# Matching: "Dialogue," said Speaker. or "Dialogue!" Speaker shouted.
_AFTER_QUOTE_RE = re.compile(
    rf'["“]([^"”]+)["”][,\s]+(?:({_SPEECH_VERBS})\s+([A-Z][a-z0-9_\'\-]+)|([A-Z][a-z0-9_\'\-]+)\s+({_SPEECH_VERBS}))',
    re.IGNORECASE,
)

# Matching: Speaker said, "Dialogue."
_BEFORE_QUOTE_RE = re.compile(
    rf'([A-Z][a-z0-9_\'\-]+)\s+({_SPEECH_VERBS})[,\s]+["“]([^"”]+)["”]',
    re.IGNORECASE,
)


@dataclass
class DialogueSegment:
    speaker: str
    text: str
    emotion: str = ""
    parenthetical: str = ""
    index: int = 0
    line: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def parse_script(
    text: str,
    default_speaker: str = DEFAULT_NARRATOR,
    enable_prose_heuristics: bool = True,
) -> list[DialogueSegment]:
    """Parse a document into an ordered list of DialogueSegment objects.

    Detects:
    1. Bracketed tags: `[John (angry)]: Get out of here.`
    2. Inline script cues: `JOHN: Get out of here.`
    3. Screenplay cues: ALL-CAPS character line followed by dialogue.
    4. Prose dialogue tags: `"Don't do it," Sarah whispered.` (if enabled)
    5. Falls back to default_speaker (Narrator) for untagged text.
    """
    clean_text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = clean_text.split("\n")

    segments: list[DialogueSegment] = []
    current_speaker = default_speaker
    current_emotion = ""
    current_parenthetical = ""

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if not line:
            i += 1
            continue

        # 1. Bracketed tags: [Character (emotion)]: Dialogue
        bracket_match = _BRACKET_TAG_RE.match(line)
        if bracket_match:
            speaker = _clean_speaker_name(bracket_match.group(1))
            emotion = (bracket_match.group(2) or "").strip()
            content = bracket_match.group(3).strip()
            if content:
                segments.append(
                    DialogueSegment(
                        speaker=speaker,
                        text=content,
                        emotion=emotion,
                        index=len(segments),
                    )
                )
            else:
                # Bracket tag with dialogue on subsequent line
                current_speaker = speaker
                current_emotion = emotion
            i += 1
            continue

        # 2. Inline script cue: CHARACTER: Dialogue
        inline_match = _INLINE_CUE_RE.match(line)
        if inline_match:
            cand_speaker = inline_match.group(1).strip()
            # If lowercase, only treat as character if it looks like a script cue (not URLs or timestamps)
            if not _is_forbidden_cue(cand_speaker):
                speaker = _clean_speaker_name(cand_speaker)
                emotion = (inline_match.group(2) or "").strip()
                content = inline_match.group(3).strip()
                segments.append(
                    DialogueSegment(
                        speaker=speaker,
                        text=content,
                        emotion=emotion,
                        index=len(segments),
                    )
                )
                i += 1
                continue

        # 3. Screenplay character cue header: ALL-CAPS on single line
        cue_match = _SCREENPLAY_CUE_RE.match(line)
        if cue_match and not line.endswith((".", ",", "!", "?", ":", ";")):
            cand = cue_match.group(1).strip()
            if cand.isupper() and len(cand) >= 2 and not _is_forbidden_cue(cand):
                current_speaker = _clean_speaker_name(cand)
                current_parenthetical = (cue_match.group(2) or "").strip()
                i += 1
                # Collect subsequent dialogue lines for this character
                dialogue_lines: list[str] = []
                while i < len(lines):
                    next_line = lines[i].strip()
                    if not next_line:
                        break
                    # Stop if next line is another cue
                    if _SCREENPLAY_CUE_RE.match(next_line) and next_line.isupper():
                        break
                    if _BRACKET_TAG_RE.match(next_line) or _INLINE_CUE_RE.match(next_line):
                        break
                    # Parenthetical on its own line: (whispering)
                    if next_line.startswith("(") and next_line.endswith(")"):
                        current_parenthetical = next_line[1:-1].strip()
                    else:
                        dialogue_lines.append(next_line)
                    i += 1

                if dialogue_lines:
                    segments.append(
                        DialogueSegment(
                            speaker=current_speaker,
                            text=" ".join(dialogue_lines),
                            emotion=current_parenthetical,
                            parenthetical=current_parenthetical,
                            index=len(segments),
                        )
                    )
                current_speaker = default_speaker
                current_parenthetical = ""
                continue

        # 4. Prose heuristics for quoted dialogue within regular paragraphs
        if enable_prose_heuristics and ('"' in line or '“' in line):
            prose_segs = _parse_prose_line(line, default_speaker)
            if prose_segs:
                for seg in prose_segs:
                    seg.index = len(segments)
                    segments.append(seg)
                i += 1
                continue

        # 5. Regular text / Narrator fallback
        segments.append(
            DialogueSegment(
                speaker=default_speaker,
                text=line,
                emotion="",
                index=len(segments),
            )
        )
        i += 1

    return _consolidate_adjacent_segments(segments)


_HEADING_RE = re.compile(r"^(?:INT\.|EXT\.|INT/EXT\.|I/E\.)\s+\S", re.IGNORECASE)
_TRANSITION_RE = re.compile(
    r"^(?:CUT TO:|FADE IN:|FADE OUT:|FADE OUT\.|DISSOLVE TO:|SMASH CUT TO:)\s*$",
    re.IGNORECASE,
)


def _is_silent_line(line: str) -> bool:
    """Scene headings and transitions are not spoken, so they get no speaker color."""
    return bool(_HEADING_RE.match(line) or _TRANSITION_RE.match(line))


def classify_lines(text: str, default_speaker: str = DEFAULT_NARRATOR) -> list[dict[str, Any]]:
    """One row per manuscript line. Silent rows are headings and transitions.

    Speaker names come from the same cue rules as ``parse_script``. The editor
    uses this for gutter color and does not parse Fountain itself.
    """
    clean = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = clean.split("\n")
    roles: list[dict[str, Any]] = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        line = raw.strip()
        number = i + 1
        if not line:
            roles.append({"line": number, "speaker": None, "silent": False})
            i += 1
            continue
        if _is_silent_line(line):
            roles.append({"line": number, "speaker": None, "silent": True})
            i += 1
            continue

        bracket_match = _BRACKET_TAG_RE.match(line)
        if bracket_match:
            speaker = _clean_speaker_name(bracket_match.group(1))
            roles.append({"line": number, "speaker": speaker, "silent": False})
            i += 1
            continue

        inline_match = _INLINE_CUE_RE.match(line)
        if inline_match and not _is_forbidden_cue(inline_match.group(1).strip()):
            speaker = _clean_speaker_name(inline_match.group(1).strip())
            roles.append({"line": number, "speaker": speaker, "silent": False})
            i += 1
            continue

        cue_match = _SCREENPLAY_CUE_RE.match(line)
        if cue_match and not line.endswith((".", ",", "!", "?", ":", ";")):
            cand = cue_match.group(1).strip()
            if cand.isupper() and len(cand) >= 2 and not _is_forbidden_cue(cand):
                speaker = _clean_speaker_name(cand)
                roles.append({"line": number, "speaker": speaker, "silent": False})
                i += 1
                while i < len(lines):
                    next_line = lines[i].strip()
                    if not next_line:
                        break
                    if _is_silent_line(next_line):
                        break
                    if _SCREENPLAY_CUE_RE.match(next_line) and next_line.isupper():
                        break
                    if _BRACKET_TAG_RE.match(next_line) or (
                        _INLINE_CUE_RE.match(next_line) and not _is_forbidden_cue(_INLINE_CUE_RE.match(next_line).group(1).strip())
                    ):
                        break
                    roles.append({"line": i + 1, "speaker": speaker, "silent": False})
                    i += 1
                continue

        speaker = default_speaker
        if ('"' in line or "“" in line):
            prose = _parse_prose_line(line, default_speaker)
            if prose:
                speaker = prose[0].speaker
        roles.append({"line": number, "speaker": speaker, "silent": False})
        i += 1
    return roles


def extract_speakers(segments: list[DialogueSegment]) -> list[str]:
    """Return a unique, ordered list of all speaker names present in segments."""
    seen: set[str] = set()
    speakers: list[str] = []
    for seg in segments:
        name = seg.speaker.strip()
        if name and name not in seen:
            seen.add(name)
            speakers.append(name)
    return speakers


def _clean_speaker_name(name: str) -> str:
    """Normalize speaker name to title case if uppercase, strip punctuation."""
    cleaned = name.strip()
    if cleaned.isupper() and len(cleaned) > 1:
        return cleaned.title()
    return cleaned


def _is_forbidden_cue(cand: str) -> bool:
    """Ignore common non-speaker patterns like http, chapter, scene, etc."""
    lowered = cand.lower().strip()
    forbidden = {
        "http", "https", "note", "warning", "caution", "tip", "hint",
        "act", "scene", "fade in", "fade out", "cut to", "int", "ext",
    }
    return lowered in forbidden or cand.isdigit()


def _parse_prose_line(line: str, default_speaker: str) -> list[DialogueSegment]:
    """Parse dialogue quotations in narrative prose."""
    segments: list[DialogueSegment] = []

    # Simple scanner splitting by quotes
    parts = re.split(r'(["“][^"”]+["”])', line)
    for part in parts:
        clean = part.strip()
        if not clean:
            continue

        if clean.startswith(('"', '“')) and clean.endswith(('"', '”')):
            quote_content = clean[1:-1].strip()
            # Try to detect attribution in preceding or succeeding text
            speaker = default_speaker
            emotion = ""

            # Check after-quote attribution
            after_match = _AFTER_QUOTE_RE.search(line)
            if after_match and quote_content in after_match.group(1):
                verb = after_match.group(2) or after_match.group(5) or ""
                speaker_name = after_match.group(3) or after_match.group(4) or ""
                if speaker_name:
                    speaker = _clean_speaker_name(speaker_name)
                    emotion = verb.lower()

            # Check before-quote attribution
            if speaker == default_speaker:
                before_match = _BEFORE_QUOTE_RE.search(line)
                if before_match and quote_content in before_match.group(3):
                    speaker = _clean_speaker_name(before_match.group(1))
                    emotion = before_match.group(2).lower()

            segments.append(
                DialogueSegment(
                    speaker=speaker,
                    text=quote_content,
                    emotion=emotion,
                )
            )
        else:
            # Narrative beat
            segments.append(
                DialogueSegment(
                    speaker=default_speaker,
                    text=clean,
                )
            )
    return segments


def _consolidate_adjacent_segments(segments: list[DialogueSegment]) -> list[DialogueSegment]:
    """Combine adjacent segments from the same speaker and emotion."""
    if not segments:
        return []

    merged: list[DialogueSegment] = []
    current = segments[0]

    for next_seg in segments[1:]:
        if next_seg.speaker == current.speaker and next_seg.emotion == current.emotion:
            # Combine text with a space
            current.text = f"{current.text} {next_seg.text}".strip()
        else:
            merged.append(current)
            current = next_seg

    merged.append(current)

    # Re-index
    for idx, seg in enumerate(merged):
        seg.index = idx

    return merged
