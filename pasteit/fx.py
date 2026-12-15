"""ffmpeg on a take. Pitch, pace, and space never call the GPU.

A take must stay between 5 and 15 seconds. Pitch uses rubberband so
the formant can stay put. Pace is atempo. Space is one frozen preset,
not a slider. The chain always ends loudnorm, a limiter, and 48 kHz mono.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from pasteit.errors import PasteItError

MIN_SECONDS = 5.0
MAX_SECONDS = 15.0

# Echo delays are frozen. They are not sliders.
SPACES: dict[str, str] = {
    "dry": "",
    "hallway": "aecho=0.8:0.88:60:0.3",
    "cave": "aecho=0.8:0.9:220:0.45",
    "open air": "aecho=0.8:0.9:20:0.15",
    "telephone": "bandpass=f=1850:width_type=h:width=3100",
    "radio": "bandpass=f=1850:width_type=h:width=3100,acrusher=bits=8:mode=log:aa=1,lowpass=f=3400",
    "inner thought": "lowpass=f=1000,volume=-4dB",
    "cathedral": "aecho=0.8:0.9:450:0.55,aecho=0.8:0.8:120:0.35",
    "megaphone": "bandpass=f=1900:width_type=h:width=2400,volume=3dB",
    "robot": "flanger=delay=3:depth=2:regen=50:width=100:speed=0.5,bandpass=f=1800:width_type=h:width=3000",
    "submerged": "lowpass=f=650,aecho=0.8:0.8:80:0.3",
    "next door": "lowpass=f=800,volume=-3dB",
}

_SILENCE = (
    "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-40dB:"
    "stop_periods=-1:stop_duration=0.05:stop_threshold=-40dB"
)


def check_length(seconds: float) -> None:
    if seconds < MIN_SECONDS:
        raise PasteItError("Keep 5 to 15 seconds")
    if seconds > MAX_SECONDS:
        raise PasteItError("Longer than 15 seconds is refused")


def filter_chain(
    pitch: float,
    pace: float,
    space: str,
    bass: float = 0.0,
    treble: float = 0.0,
    quiver: float = 0.0,
    formant: bool = True,
) -> str:
    """Pitch, then pace, then tone EQ/quiver, then one space, then level."""
    preset = SPACES.get(space)
    if preset is None:
        raise PasteItError("Unknown space preset")
    parts: list[str] = []
    if pitch:
        ratio = 2 ** (float(pitch) / 12)
        formant_mode = "preserved" if formant else "shifted"
        parts.append(f"rubberband=pitch={ratio:.6f}:formant={formant_mode}:pitchq=quality")
    if pace and abs(float(pace) - 1) > 0.001:
        parts.append(f"atempo={float(pace):.4f}")
    if bass and abs(float(bass)) > 0.1:
        parts.append(f"bass=g={float(bass):.1f}:f=180")
    if treble and abs(float(treble)) > 0.1:
        parts.append(f"treble=g={float(treble):.1f}:f=3500")
    if quiver and float(quiver) > 0.01:
        depth = min(0.6, float(quiver) * 0.5)
        parts.append(f"vibrato=f=5.5:d={depth:.2f}")
    if preset:
        parts.append(preset)
    parts.append("loudnorm=I=-20:TP=-1.5:LRA=11")
    parts.append("alimiter=limit=0.841395")
    parts.append("aformat=sample_fmts=s16:channel_layouts=mono:sample_rates=48000")
    return ",".join(parts)


def probe_duration(path: Path) -> float:
    proc = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "csv=p=0",
            str(path),
        ]
    )
    try:
        return float(proc.stdout.decode().strip())
    except ValueError as exc:
        raise PasteItError("Could not read the take length") from exc


def decode_wav(source: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-ar",
            "48000",
            "-ac",
            "1",
            str(dest),
        ]
    )


def render_region(
    source: Path,
    dest: Path,
    start: float,
    end: float,
    pitch: float,
    pace: float,
    space: str,
    bass: float = 0.0,
    treble: float = 0.0,
    quiver: float = 0.0,
    formant: bool = True,
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-ss",
            f"{start:.3f}",
            "-to",
            f"{end:.3f}",
            "-af",
            filter_chain(pitch, pace, space, bass=bass, treble=treble, quiver=quiver, formant=formant),
            str(dest),
        ]
    )


def cut_edge_silence(source: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    _run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-af",
            _SILENCE,
            "-ar",
            "48000",
            "-ac",
            "1",
            str(dest),
        ]
    )


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=40 * 60)
    except FileNotFoundError as exc:
        raise PasteItError("ffmpeg is not available") from exc
    except subprocess.TimeoutExpired as exc:
        raise PasteItError("The take filter took too long") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode(errors="replace").strip()[-240:]
        raise PasteItError(detail or "ffmpeg failed")
    return proc
