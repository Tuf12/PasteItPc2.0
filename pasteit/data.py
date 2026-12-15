"""Studio data directory."""

from __future__ import annotations

from pathlib import Path

DEFAULT_DATA_DIR = Path.home() / ".local" / "share" / "pasteit-studio"


def ensure_data_dir(path: Path | None = None) -> Path:
    """Create the studio root and the empty cache folders."""
    root = (path or DEFAULT_DATA_DIR).expanduser().resolve()
    (root / "cache" / "lines").mkdir(parents=True, exist_ok=True)
    (root / "cache" / "previews").mkdir(parents=True, exist_ok=True)
    return root
