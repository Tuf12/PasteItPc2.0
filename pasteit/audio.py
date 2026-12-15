"""Turn speech-server audio into one file.

Kokoro and Chatterbox emit 24 kHz. VoxCPM2 emits 48 kHz. join_scene_wav
resamples every turn to 48 kHz mono before the pauses are inserted, so
a mixed scene does not change speed when the engines change.
Same-speaker pauses default to 160 ms. The joined scene is WAV.
A one-document stitch can still be encoded as MP3.
"""

from __future__ import annotations

import io
import shutil
import subprocess
import wave
from pathlib import Path

from pasteit.errors import PasteItError


def save_pcm_wav(raw: bytes, dest: Path) -> None:
    """Store response bytes as 16-bit mono WAV."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if _is_pcm_mono_wav(raw):
        dest.write_bytes(raw)
        return
    ffmpeg = _ffmpeg()
    temporary = dest.with_suffix(".incoming")
    temporary.write_bytes(raw)
    try:
        _run(
            [
                ffmpeg,
                "-nostdin",
                "-y",
                "-i",
                str(temporary),
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(dest),
            ]
        )
    finally:
        temporary.unlink(missing_ok=True)


CHUNK_GAP_MS = 160


def wav_duration(path: Path) -> float:
    """Length of a WAV file in seconds."""
    with wave.open(str(path), "rb") as handle:
        rate = handle.getframerate()
        frames = handle.getnframes()
    if rate <= 0:
        return 0.0
    return frames / float(rate)


SCENE_RATE = 48000


def join_scene_wav(segments_with_gaps: list[tuple[Path, int]], dest: Path) -> None:
    """Resample every turn to 48 kHz mono 16-bit, then insert each leading pause.

    The pause is not taken from the first file's rate. A later second engine
    joins the same way as a one-engine scene.
    """
    if not segments_with_gaps:
        raise PasteItError("There are no audio pieces to join")
    ffmpeg = _ffmpeg()
    dest.parent.mkdir(parents=True, exist_ok=True)
    concat_list = dest.with_suffix(".concat.txt")
    silence_files: dict[int, Path] = {}
    resampled: list[Path] = []
    try:
        lines: list[str] = []
        for index, (path, gap_ms) in enumerate(segments_with_gaps):
            if index > 0 and gap_ms > 0:
                if gap_ms not in silence_files:
                    silence_path = dest.with_suffix(f".silence_{gap_ms}.wav")
                    _write_silence(silence_path, SCENE_RATE, gap_ms)
                    silence_files[gap_ms] = silence_path
                lines.append(f"file '{_quote(silence_files[gap_ms])}'")
            held = dest.with_suffix(f".turn_{index}.wav")
            _run(
                [
                    ffmpeg,
                    "-nostdin",
                    "-y",
                    "-i",
                    str(path),
                    "-ar",
                    str(SCENE_RATE),
                    "-ac",
                    "1",
                    "-c:a",
                    "pcm_s16le",
                    str(held),
                ]
            )
            resampled.append(held)
            lines.append(f"file '{_quote(held)}'")
        concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
        _run(
            [
                ffmpeg,
                "-nostdin",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_list),
                "-c:a",
                "pcm_s16le",
                str(dest),
            ]
        )
    finally:
        for path in resampled:
            path.unlink(missing_ok=True)
        for path in silence_files.values():
            path.unlink(missing_ok=True)
        concat_list.unlink(missing_ok=True)


def stitch_wavs(paths: list[Path], dest: Path, gap_ms: int = CHUNK_GAP_MS, max_seconds: float | None = None) -> None:
    """Join WAV chunks with a short pause and encode one MP3.

    max_seconds cuts the finished file so a sample can stop at one minute
    even when the last section runs past that.
    """
    if not paths:
        raise PasteItError("There are no audio pieces to join")
    ffmpeg = _ffmpeg()
    rate = _wav_rate(paths[0])
    silence = dest.with_suffix(".silence.wav")
    concat_list = dest.with_suffix(".concat.txt")
    try:
        _write_silence(silence, rate, gap_ms)
        lines: list[str] = []
        for index, path in enumerate(paths):
            if index:
                lines.append(f"file '{_quote(silence)}'")
            lines.append(f"file '{_quote(path)}'")
        concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
        dest.parent.mkdir(parents=True, exist_ok=True)
        command = [
            ffmpeg,
            "-nostdin",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
        ]
        if max_seconds is not None and max_seconds > 0:
            command.extend(["-t", f"{max_seconds:.3f}"])
        command.extend(["-c:a", "libmp3lame", "-q:a", "2", str(dest)])
        _run(command)
    finally:
        silence.unlink(missing_ok=True)
        concat_list.unlink(missing_ok=True)


def stitch_segments(
    segments_with_gaps: list[tuple[Path, int]],
    dest: Path,
    max_seconds: float | None = None,
) -> None:
    """Join WAV segments with variable pauses (e.g. natural dialogue gaps) into one MP3.

    segments_with_gaps is a list of (path_to_wav, leading_pause_ms).
    """
    if not segments_with_gaps:
        raise PasteItError("There are no audio pieces to join")
    ffmpeg = _ffmpeg()
    rate = _wav_rate(segments_with_gaps[0][0])
    concat_list = dest.with_suffix(".concat.txt")
    silence_files: dict[int, Path] = {}
    try:
        lines: list[str] = []
        for index, (path, gap_ms) in enumerate(segments_with_gaps):
            if index > 0 and gap_ms > 0:
                if gap_ms not in silence_files:
                    silence_path = dest.with_suffix(f".silence_{gap_ms}.wav")
                    _write_silence(silence_path, rate, gap_ms)
                    silence_files[gap_ms] = silence_path
                lines.append(f"file '{_quote(silence_files[gap_ms])}'")
            lines.append(f"file '{_quote(path)}'")

        concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")
        dest.parent.mkdir(parents=True, exist_ok=True)
        command = [
            ffmpeg,
            "-nostdin",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
        ]
        if max_seconds is not None and max_seconds > 0:
            command.extend(["-t", f"{max_seconds:.3f}"])
        command.extend(["-c:a", "libmp3lame", "-q:a", "2", str(dest)])
        _run(command)
    finally:
        for s_path in silence_files.values():
            s_path.unlink(missing_ok=True)
        concat_list.unlink(missing_ok=True)


def apply_speed(wav_bytes: bytes, speed: float) -> bytes:
    """Change tempo without changing pitch. Speed 1 returns the same bytes."""
    if abs(speed - 1.0) < 0.01:
        return wav_bytes
    ffmpeg = _ffmpeg()
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(prefix="pasteit-speed-") as folder:
        source = Path(folder) / "in.wav"
        target = Path(folder) / "out.wav"
        source.write_bytes(wav_bytes)
        _run(
            [
                ffmpeg,
                "-nostdin",
                "-y",
                "-i",
                str(source),
                "-filter:a",
                f"atempo={speed:.2f}",
                "-c:a",
                "pcm_s16le",
                str(target),
            ]
        )
        return target.read_bytes()


def write_wav_bytes(samples, sample_rate: int) -> bytes:
    """Pack a float waveform into a 16-bit mono WAV."""
    import numpy as np

    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if audio.size == 0:
        raise PasteItError("The voice model returned silence")
    peak = float(np.max(np.abs(audio)))
    if peak > 1.5:
        audio = audio / peak
    pcm = np.clip(audio, -1.0, 1.0)
    pcm = (pcm * 32767.0).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(sample_rate))
        handle.writeframes(pcm.tobytes())
    return buffer.getvalue()


def _write_silence(path: Path, rate: int, gap_ms: int) -> None:
    frames = max(1, int(rate * gap_ms / 1000))
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * frames)


def _wav_rate(path: Path) -> int:
    with wave.open(str(path), "rb") as handle:
        return handle.getframerate()


def _is_pcm_mono_wav(raw: bytes) -> bool:
    if not raw.startswith(b"RIFF"):
        return False
    try:
        with wave.open(io.BytesIO(raw), "rb") as handle:
            return handle.getnchannels() == 1 and handle.getsampwidth() == 2
    except wave.Error:
        return False


def _ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise PasteItError("ffmpeg is not installed, so PasteIt cannot build the MP3")
    return path


def _run(command: list[str]) -> None:
    result = subprocess.run(command, capture_output=True, check=False)
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace")[-500:].strip()
        raise PasteItError(detail or "ffmpeg failed while building audio")


def _quote(path: Path) -> str:
    return str(path).replace("'", "'\\''")
