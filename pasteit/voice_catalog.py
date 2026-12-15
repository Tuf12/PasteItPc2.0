"""Voice ids and catalogs for PasteIt speech engines."""

from __future__ import annotations

from pathlib import Path

from pasteit.speech_engines import ENGINE_CHATTERBOX, ENGINE_KOKORO, ENGINE_VOXXCPM2

DEFAULT_KOKORO_VOICE = "af_bella"
DEFAULT_CHATTERBOX_VOICE = "builtin"
DEFAULT_VOX_VOICE = "clear_narrator"

# Turbo ships one stock speaker in conds.pt. Named clones use a local reference
# clip. "clone" uses whatever WAV the user picks.
CHATTERBOX_VOICES: tuple[dict[str, str], ...] = (
    {"id": "builtin", "name": "Built-in voice"},
    {"id": "stewie", "name": "Stewie"},
    {"id": "clone", "name": "Reference WAV (clone)"},
)

# Stewie is the Chatterbox website demo (the generated cooking clip), not a
# television recording. Turbo clones this file when that voice is selected.
_CHATTERBOX_PRESET_WAVS = {
    "stewie": ("voices", "chatterbox", "stewie.wav"),
}

_CHATTERBOX_IDS = {item["id"] for item in CHATTERBOX_VOICES}

# Named control phrases. VoxCPM2 has no speaker files; each row is a style the model can sample.
VOX_VOICES: tuple[dict[str, str], ...] = (
    {"id": "clear_narrator", "name": "Clear narrator", "instructions": "calm adult narrator, clear American English, steady pace"},
    {"id": "warm_woman", "name": "Warm woman", "instructions": "warm adult woman, clear and steady, friendly"},
    {"id": "bright_woman", "name": "Bright woman", "instructions": "bright young woman, energetic and clear"},
    {"id": "deep_man", "name": "Deep man", "instructions": "deep adult man, calm and resonant"},
    {"id": "young_man", "name": "Young man", "instructions": "young adult man, casual and clear"},
    {"id": "british_woman", "name": "British woman", "instructions": "adult British woman, clear and measured"},
    {"id": "british_man", "name": "British man", "instructions": "adult British man, calm and articulate"},
    {"id": "news_anchor", "name": "News anchor", "instructions": "professional news anchor, neutral American English, crisp"},
    {"id": "storyteller", "name": "Storyteller", "instructions": "expressive storyteller, warm and unhurried"},
    {"id": "custom", "name": "Custom", "instructions": ""},
)

_VOX_BY_ID = {item["id"]: item for item in VOX_VOICES}

# English Kokoro-82M ids. The second letter is the gender: f female, m male.
# There is no bare "af" voice in this model; that name belongs to a different pack.
KOKORO_VOICE_IDS: tuple[str, ...] = (
    "af_alloy",
    "af_aoede",
    "af_bella",
    "af_heart",
    "af_jessica",
    "af_kore",
    "af_nicole",
    "af_nova",
    "af_river",
    "af_sarah",
    "af_sky",
    "am_adam",
    "am_echo",
    "am_eric",
    "am_fenrir",
    "am_liam",
    "am_michael",
    "am_onyx",
    "am_puck",
    "am_santa",
    "bf_alice",
    "bf_emma",
    "bf_isabella",
    "bf_lily",
    "bm_daniel",
    "bm_fable",
    "bm_george",
    "bm_lewis",
)

_KOKORO_IDS = set(KOKORO_VOICE_IDS)
_KOKORO_ACCENT = {"a": "American", "b": "British"}
_KOKORO_GENDER = {"f": "female", "m": "male"}


def kokoro_label(voice_id: str) -> str:
    """Menu text that includes the id Kokoro will speak."""
    code, _, name = (voice_id or "").partition("_")
    accent = _KOKORO_ACCENT.get(code[:1], "")
    gender = _KOKORO_GENDER.get(code[1:2], "")
    pretty = name.replace("_", " ").title() if name else voice_id
    traits = " ".join(part for part in (accent, gender) if part)
    if traits:
        return f"{pretty} — {traits} ({voice_id})"
    return voice_id


def list_kokoro_voices() -> list[dict[str, str]]:
    return [{"id": voice_id, "name": kokoro_label(voice_id)} for voice_id in KOKORO_VOICE_IDS]


def list_chatterbox_voices() -> list[dict[str, str]]:
    return [{"id": item["id"], "name": item["name"]} for item in CHATTERBOX_VOICES]


def chatterbox_preset_wav(voice_id: str) -> Path | None:
    """Local reference clip for a built-in Chatterbox clone, or None."""
    parts = _CHATTERBOX_PRESET_WAVS.get((voice_id or "").strip())
    if not parts:
        return None
    return Path(__file__).resolve().parents[1].joinpath(*parts)


def list_vox_voices() -> list[dict[str, str]]:
    return [{"id": item["id"], "name": item["name"]} for item in VOX_VOICES]


def vox_instructions_for(voice_id: str) -> str | None:
    """Control phrase for a built-in Vox sample. None means leave the typed phrase alone."""
    row = _VOX_BY_ID.get((voice_id or "").strip())
    if row is None or row["id"] == "custom":
        return None
    return row["instructions"]


def voices_for_engine(engine: str, remote: list[dict[str, str]] | None = None) -> list[dict[str, str]]:
    if engine == ENGINE_KOKORO:
        return list_kokoro_voices()
    if engine == ENGINE_CHATTERBOX:
        return list_chatterbox_voices()
    if engine == ENGINE_VOXXCPM2:
        return list_vox_voices()
    return list(remote or [])


def parse_remote_catalog(payload: object) -> list[dict[str, str]]:
    """Normalize GET /v1/audio/voices (or similar) into id/name rows."""
    items: object
    if isinstance(payload, dict):
        if isinstance(payload.get("voices"), list):
            items = payload["voices"]
        elif isinstance(payload.get("data"), list):
            items = payload["data"]
        else:
            return []
    elif isinstance(payload, list):
        items = payload
    else:
        return []

    voices: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        voice_id = str(item.get("id") or item.get("voice") or item.get("name") or "").strip()
        if not voice_id or voice_id in seen:
            continue
        seen.add(voice_id)
        name = str(item.get("name") or item.get("label") or voice_id).strip() or voice_id
        voices.append({"id": voice_id, "name": name})
    return voices