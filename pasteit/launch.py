"""Open the studio in its own browser window, with the PasteIt icon.

Chromium is launched with --app and a private user-data-dir so the
studio is not a tab in the everyday browser. The window class is
PasteItStudio. wmctrl finds that window and a small Xlib helper sets
_NET_WM_ICON, because the app browser only supplies a tiny default.
Closing the window is what asks the server to exit.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import threading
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


def open_studio_window(
    url: str,
    profile: Path,
    launched: list | None = None,
) -> subprocess.Popen | None:
    """Open url in a window that is separate from the everyday browser.

    Returns the browser process when this call started one. ``launched`` receives
    that process before the icon is applied, so a quit during startup can still
    close the window.
    """
    profile.mkdir(parents=True, exist_ok=True)
    process = _launch_browser(url, profile)
    if launched is not None and process is not None:
        launched.append(process)
    threading.Thread(target=_apply_window_icon, daemon=True, name="pasteit-icon").start()
    return process


def watch_studio_window(on_close, process: subprocess.Popen | None = None) -> None:
    """Call on_close once the PasteIt window has been seen and then closed."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if _pasteit_window_id() is not None:
            break
        if process is not None and process.poll() is not None:
            on_close()
            return
        time.sleep(0.25)
    else:
        return
    process_tracks_window = process is not None and process.poll() is None
    missing = 0
    while missing < 3:
        window_open = _pasteit_window_id() is not None
        process_dead = process_tracks_window and process is not None and process.poll() is not None
        if process_dead or not window_open:
            missing += 1
        else:
            missing = 0
        time.sleep(0.4)
    on_close()


def close_studio_process(process: subprocess.Popen | None) -> None:
    """Stop the browser this command opened."""
    if process is None or process.poll() is not None:
        return
    _signal_group(process, signal.SIGTERM)
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        _signal_group(process, signal.SIGKILL)
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            return


def _signal_group(process: subprocess.Popen, sig: int) -> None:
    try:
        os.killpg(process.pid, sig)
    except (ProcessLookupError, PermissionError):
        return


def _launch_browser(url: str, profile: Path) -> subprocess.Popen | None:
    browser = next((path for name in _CHROMIUM if (path := shutil.which(name))), None)
    if browser:
        return subprocess.Popen(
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
    firefox = shutil.which("firefox")
    if firefox:
        return subprocess.Popen(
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
    import webbrowser

    webbrowser.open(url)
    return None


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
    for delay in (0.25, 0.5, 1.0, 2.0, 3.5):
        time.sleep(delay)
        window_id = _pasteit_window_id()
        if window_id is not None:
            _set_net_wm_icon(window_id, png)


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
