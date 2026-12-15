"""Studio data directory.

Everything PasteIt Studio keeps on disk lives under one root. The API process,
the SQLite project tree, and the audio cache share that root. Speech
model weights stay in their own environments and are not copied here.
"""

from __future__ import annotations

from pathlib import Path

# XDG-style default. Tests pass an explicit path so they never touch this.
DEFAULT_DATA_DIR = Path.home() / ".local" / "share" / "pasteit-studio"


def ensure_data_dir(path: Path | None = None) -> Path:
    """Create the studio root and the empty cache folders.

    cache/lines holds rendered scene chunks. cache/previews holds
    highlight-to-speak clips that must not invalidate a scene render.
    """
    root = (path or DEFAULT_DATA_DIR).expanduser().resolve()
    (root / "cache" / "lines").mkdir(parents=True, exist_ok=True)
    (root / "cache" / "previews").mkdir(parents=True, exist_ok=True)
    return root
