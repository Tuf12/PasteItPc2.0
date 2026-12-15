"""Open the studio in its own browser window, with the PasteIt icon."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

APP_CLASS = "PasteItStudio"

_CHROMIUM = (
    "brave-browser",
    "brave-browser-stable",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
)


def studio_is_running(port: int) -> bool:
    """True when this port is already serving the PasteIt studio."""
    url = f"http://127.0.0.1:{port}/api/studio"
    try:
        with urllib.request.urlopen(url, timeout=0.5) as resp:
            if resp.status != 200:
                return False
            payload = json.loads(resp.read().decode())
    except (OSError, ValueError, json.JSONDecodeError):
        return False
    return isinstance(payload, dict) and "scene_title" in payload


def open_studio_window(url: str, profile: Path) -> None:
    """Open url in a window that is separate from the everyday browser."""
    profile.mkdir(parents=True, exist_ok=True)
    browser = next((path for name in _CHROMIUM if (path := shutil.which(name))), None)
    if browser:
        subprocess.Popen(
            [
                browser,
                f"--app={url}",
                f"--class={APP_CLASS}",
                f"--name={APP_CLASS}",
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-sync",
            ],
            start_new_session=True,
        )
    else:
        firefox = shutil.which("firefox")
        if firefox:
            subprocess.Popen(
                [
                    firefox,
                    "--class",
                    APP_CLASS,
                    "--name",
                    APP_CLASS,
                    "--profile",
                    str(profile / "firefox"),
                    "--no-remote",
                    url,
                ],
                start_new_session=True,
            )
        else:
            import webbrowser

            webbrowser.open(url)
    _apply_window_icon()


def _icon_file() -> Path | None:
    root = Path(__file__).resolve().parent
    for path in (
        root / "static" / "icons" / "icon-512.png",
        root.parent / "web" / "public" / "icons" / "icon-512.png",
    ):
        if path.is_file():
            return path
    return None


def _apply_window_icon() -> None:
    """Put the PasteIt mark on the window. The app browser only supplies a tiny default."""
    png = _icon_file()
    if png is None or shutil.which("wmctrl") is None:
        return
    window_id = None
    for _ in range(40):
        window_id = _pasteit_window_id()
        if window_id is not None:
            break
        time.sleep(0.25)
    if window_id is None:
        return
    _set_net_wm_icon(window_id, png)
    time.sleep(1.5)
    again = _pasteit_window_id()
    if again is not None:
        _set_net_wm_icon(again, png)


def _pasteit_window_id() -> int | None:
    try:
        out = subprocess.check_output(["wmctrl", "-lx"], text=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    for line in out.splitlines():
        if APP_CLASS in line:
            return int(line.split()[0], 16)
    return None


def _set_net_wm_icon(window_id: int, png: Path) -> None:
    script = r"""
import sys
from PIL import Image
from Xlib import display
from Xlib.Xatom import CARDINAL

window_id = int(sys.argv[1], 0)
img = Image.open(sys.argv[2]).convert("RGBA")
data = []
for size in (48, 128):
    frame = img.resize((size, size), Image.Resampling.LANCZOS)
    data.append(size)
    data.append(size)
    for red, green, blue, alpha in frame.getdata():
        data.append((alpha << 24) | (red << 16) | (green << 8) | blue)
disp = display.Display()
window = disp.create_resource_object("window", window_id)
window.change_property(disp.intern_atom("_NET_WM_ICON"), CARDINAL, 32, data)
disp.flush()
"""
    subprocess.run(["/usr/bin/python3", "-c", script, hex(window_id), str(png)], check=False)
