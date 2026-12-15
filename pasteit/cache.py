"""Content-hashed audio cache for TTS chunks and speech selections.

The key is a hash of the spoken text, engine, voice, instructions, and
the reference clip's path, size, and mtime. Changing a baked voice
changes the mtime, so that character's lines miss and are spoken again.
Files land in a two-character bucket and are replaced atomically.
An empty write is refused so a failed synthesis is not cached as silence.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger("pasteit.cache")


def compute_chunk_key(
    text: str,
    speech: dict[str, Any],
    extra: dict[str, Any] | None = None,
) -> str:
    """Compute a deterministic 32-character SHA256 hash for an audio synthesis request."""
    ref = speech.get("reference_wav_path") or speech.get("reference_wav") or ""
    if ref:
        try:
            ref_path = Path(ref)
            if ref_path.is_file():
                # Include file size and mtime so changes to the reference WAV invalidate the cache
                stat = ref_path.stat()
                ref = f"{ref_path.resolve()}:{stat.st_size}:{int(stat.st_mtime)}"
        except OSError:
            pass

    payload = {
        "text": text.strip(),
        "engine": str(speech.get("engine") or "").strip(),
        "model": str(speech.get("model") or "").strip(),
        "voice": str(speech.get("voice") or "").strip(),
        "instructions": str(speech.get("instructions") or "").strip(),
        "reference": str(ref).strip(),
    }
    if extra:
        payload.update(extra)

    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:32]


class AudioCache:
    """Persistent, content-addressed disk cache for synthesized audio."""

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._hits = 0
        self._misses = 0

    def path_for(self, key: str, ext: str = ".wav") -> Path:
        """Return the destination path for a given cache key."""
        # Use two-character prefix directory structure to keep directory listings fast
        prefix = key[:2]
        bucket = self.cache_dir / prefix
        bucket.mkdir(parents=True, exist_ok=True)
        return bucket / f"{key}{ext}"

    def get(self, key: str, ext: str = ".wav") -> Path | None:
        """Return cached path if it exists and is non-empty, otherwise None."""
        path = self.path_for(key, ext)
        if path.is_file() and path.stat().st_size > 0:
            self._hits += 1
            return path
        self._misses += 1
        return None

    def has(self, key: str, ext: str = ".wav") -> bool:
        """Check whether a key exists in cache without incrementing hit/miss counters."""
        path = self.path_for(key, ext)
        return path.is_file() and path.stat().st_size > 0

    def put_file(self, key: str, source: Path, ext: str = ".wav") -> Path:
        """Store an existing audio file in the cache atomically."""
        dest = self.path_for(key, ext)
        if dest == source:
            return dest
        temp = dest.with_suffix(f".tmp.{os.getpid()}")
        shutil.copy2(source, temp)
        temp.replace(dest)
        return dest

    def put_bytes(self, key: str, data: bytes, ext: str = ".wav") -> Path:
        """Store WAV bytes. An empty write is not a cache hit."""
        dest = self.path_for(key, ext)
        temp = dest.with_suffix(f".tmp.{os.getpid()}")
        temp.write_bytes(data)
        if temp.stat().st_size == 0:
            temp.unlink(missing_ok=True)
            raise RuntimeError("Refusing to cache empty audio")
        temp.replace(dest)
        return dest

    def get_or_synthesize(
        self,
        key: str,
        synthesizer: Callable[[Path], None],
        ext: str = ".wav",
    ) -> tuple[Path, bool]:
        """Fetch cached audio or synthesize it atomically.

        Returns (path, was_cached).
        """
        cached = self.get(key, ext)
        if cached is not None:
            return cached, True

        dest = self.path_for(key, ext)
        temp = dest.with_suffix(f".tmp.{os.getpid()}")
        try:
            synthesizer(temp)
            if not temp.is_file() or temp.stat().st_size == 0:
                raise RuntimeError(f"Synthesizer failed to produce output at {temp}")
            temp.replace(dest)
        finally:
            if temp.is_file():
                try:
                    temp.unlink()
                except OSError:
                    pass
        return dest, False

    def stats(self) -> dict[str, Any]:
        """Return cache metrics and disk utilization."""
        total_files = 0
        total_bytes = 0
        for entry in self.cache_dir.rglob("*.wav"):
            if entry.is_file():
                total_files += 1
                try:
                    total_bytes += entry.stat().st_size
                except OSError:
                    pass
        for entry in self.cache_dir.rglob("*.mp3"):
            if entry.is_file():
                total_files += 1
                try:
                    total_bytes += entry.stat().st_size
                except OSError:
                    pass

        return {
            "hits": self._hits,
            "misses": self._misses,
            "total_files": total_files,
            "size_bytes": total_bytes,
            "size_mb": round(total_bytes / (1024 * 1024), 2),
            "directory": str(self.cache_dir),
        }

    def clear(self) -> int:
        """Remove all files from the cache."""
        count = 0
        for item in self.cache_dir.iterdir():
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
                count += 1
            elif item.is_file():
                try:
                    item.unlink()
                    count += 1
                except OSError:
                    pass
        self._hits = 0
        self._misses = 0
        return count

    def remove(self, key: str, ext: str = ".wav") -> bool:
        path = self.path_for(key, ext)
        if not path.is_file():
            return False
        path.unlink()
        return True
