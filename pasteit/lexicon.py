"""Respell words before they are spoken. The manuscript spelling stays in the editor."""

from __future__ import annotations

import re

_TAG_RE = re.compile(r"\[[^\[\]]+\]")


def apply_lexicon(text: str, rows: list[tuple[str, str]]) -> str:
    """Replace whole words. Text inside a Chatterbox tag is left alone.

    Tags are parked behind NUL placeholders first so a respelling of
    "whisper" cannot rewrite [whisper]. Matching is case-insensitive
    and whole-word, so "AI" does not hit the middle of "said".
    """
    held: dict[str, str] = {}

    def _hold(match: re.Match[str]) -> str:
        token = f"\x00{len(held)}\x00"
        held[token] = match.group(0)
        return token

    spoken = _TAG_RE.sub(_hold, text or "")
    for written, replacement in rows:
        word = (written or "").strip()
        if not word or any(char.isspace() for char in word):
            continue
        spoken = re.sub(
            rf"\b{re.escape(word)}\b",
            lambda _match, value=replacement: value,
            spoken,
            flags=re.IGNORECASE,
        )
    for token, tag in held.items():
        spoken = spoken.replace(token, tag)
    return spoken
