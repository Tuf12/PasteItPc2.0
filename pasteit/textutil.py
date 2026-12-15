"""Turn markdown and plain text into speakable chunks.

Headings lose their hashes so they are read as titles. A colon in a
heading is swapped for a comma so "Chapter 1: Title" is not parsed as
a speaker cue. Fenced code is dropped. Link labels stay and URLs go.
"""

from __future__ import annotations

import re

_FENCE = re.compile(r"(^|\n)(`{3,}|~{3,}).*?\n\2[^\n]*", re.DOTALL)
_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*")
_QUOTE = re.compile(r"^\s{0,3}>\s?")
_RULE = re.compile(r"^\s*([-*_]\s*){3,}$")
_BROKEN_RULE = re.compile(r"^[\s\\_\-–—]+$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$")
_BOLD = re.compile(r"(\*\*|__)")
_ITALIC = re.compile(r"(?<!\*)\*(?!\*)([^*]+)(?<!\*)\*(?!\*)")
_UNDER = re.compile(r"(?<!_)_(?!_)([^_]+)(?<!_)_(?!_)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def suggest_title(text: str) -> str:
    for line in text.splitlines():
        cleaned = _HEADING.sub("", line).strip().strip("*_`")
        if cleaned:
            return cleaned[:80]
    return "Untitled"


def markdown_to_speech(text: str, skip_code_blocks: bool = True) -> str:
    """Make a markdown document readable aloud.

    Fenced code is dropped when skip_code_blocks is set. Link labels stay,
    and the URLs go away, so the recording matches the words on the page.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    normalized = _HTML_COMMENT.sub("", normalized)
    if skip_code_blocks:
        normalized = _FENCE.sub(r"\1", normalized)
    normalized = _IMAGE.sub(r"\1", normalized)
    normalized = _LINK.sub(r"\1", normalized)

    lines: list[str] = []
    for line in normalized.split("\n"):
        if skip_code_blocks and (line.lstrip().startswith("```") or line.lstrip().startswith("~~~")):
            continue
        if _HEADING.match(line):
            # A colon here would look like a speaker cue (`Chapter 1: Title`).
            line = _HEADING.sub("", line).replace(":", ",", 1)
        line = _QUOTE.sub("", line)
        if _RULE.match(line) or _TABLE_RULE.match(line) or _BROKEN_RULE.match(line):
            lines.append("")
            continue
        if "|" in line and line.strip().startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            line = ", ".join(cell for cell in cells if cell)
        line = _BOLD.sub("", line)
        line = _ITALIC.sub(r"\1", line)
        line = _UNDER.sub(r"\1", line)
        line = line.replace("`", "")
        lines.append(line.rstrip())

    spoken = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return spoken.strip()


def chunk_text(text: str, target: int = 500) -> list[str]:
    """Split speakable text on paragraph and sentence boundaries.

    target is the preferred size. A single sentence may run up to twice that,
    and a single overlong word is split only as a last resort.
    """
    target = max(80, int(target))
    hard_max = max(target, min(target * 2, 1200))
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    pieces: list[str] = []
    for paragraph in paragraphs:
        if len(paragraph) <= hard_max:
            pieces.append(paragraph)
        else:
            pieces.extend(_split_long(paragraph, hard_max))

    chunks: list[str] = []
    buffer = ""
    for piece in pieces:
        if not buffer:
            buffer = piece
            continue
        if len(buffer) + 2 + len(piece) <= target:
            buffer = f"{buffer}\n\n{piece}"
        else:
            chunks.append(buffer)
            buffer = piece
    if buffer:
        chunks.append(buffer)
    return chunks


def _split_long(text: str, hard_max: int) -> list[str]:
    sentences = [part.strip() for part in _SENTENCE.split(text) if part.strip()]
    if len(sentences) <= 1:
        return _split_words(text, hard_max)
    chunks: list[str] = []
    buffer = ""
    for sentence in sentences:
        if len(sentence) > hard_max:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            chunks.extend(_split_words(sentence, hard_max))
            continue
        if not buffer:
            buffer = sentence
        elif len(buffer) + 1 + len(sentence) <= hard_max:
            buffer = f"{buffer} {sentence}"
        else:
            chunks.append(buffer)
            buffer = sentence
    if buffer:
        chunks.append(buffer)
    return chunks


def _split_words(text: str, hard_max: int) -> list[str]:
    chunks: list[str] = []
    buffer = ""
    for word in text.split():
        if len(word) > hard_max:
            if buffer:
                chunks.append(buffer)
                buffer = ""
            for start in range(0, len(word), hard_max):
                chunks.append(word[start : start + hard_max])
            continue
        if not buffer:
            buffer = word
        elif len(buffer) + 1 + len(word) <= hard_max:
            buffer = f"{buffer} {word}"
        else:
            chunks.append(buffer)
            buffer = word
    if buffer:
        chunks.append(buffer)
    return chunks
