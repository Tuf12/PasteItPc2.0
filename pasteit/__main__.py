"""Start the studio and open it in its own window."""

from __future__ import annotations

import argparse
import logging
import subprocess
import sys
import threading
import time
from pathlib import Path

import uvicorn

from pasteit import __version__
from pasteit.api import create_app
from pasteit.data import DEFAULT_DATA_DIR, ensure_data_dir
from pasteit.launch import close_studio_process, open_studio_window, studio_is_running, watch_studio_window
from pasteit.net import ensure_phone_https, listen_hosts, listen_sockets, tailscale_ipv4


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PasteIt Studio")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="Studio data directory")
    parser.add_argument("--port", type=int, default=8000, help="Port for the studio (default 8000)")
    parser.add_argument("--no-open", action="store_true", help="Do not open the PasteIt window")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    data_dir = ensure_data_dir(args.data_dir)
    tailscale = tailscale_ipv4()
    phone = ensure_phone_https(args.port)
    url = f"http://127.0.0.1:{args.port}/"
    profile = data_dir / "app-window"

    # A second `pasteit` focuses the window that is already open.
    # It does not start another API process or another GPU seat.
    if studio_is_running(args.port):
        print(f"PasteIt Studio is already running at {url}", flush=True)
        _print_phone(tailscale, args.port, phone)
        if not args.no_open:
            open_studio_window(url, profile)
        return 0

    # Pre-bound sockets let one uvicorn process listen on loopback and
    # the Tailscale address. uvicorn itself only accepts a single host.
    hosts = listen_hosts(tailscale)
    sockets = listen_sockets(hosts, args.port)
    app = create_app(data_dir)
    if phone.ready and phone.origin and tailscale:
        app.state.phone_https = phone.origin
        app.state.phone_host = tailscale
    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=args.port,
        log_level="info",
        timeout_graceful_shutdown=3,
    )
    server = uvicorn.Server(config)
    app.state.server = server
    launched: list[subprocess.Popen] = []

    print(f"PasteIt Studio {__version__}", flush=True)
    print(f"Studio {url}", flush=True)
    _print_phone(tailscale, args.port, phone)
    print(f"Data {data_dir}", flush=True)

    if not args.no_open:
        threading.Thread(
            target=_open_when_ready,
            args=(server, url, profile, launched),
            name="pasteit-window",
            daemon=True,
        ).start()

    try:
        server.run(sockets=sockets)
    except KeyboardInterrupt:
        pass
    finally:
        close_studio_process(launched[0] if launched else None)
    return 0


def _print_phone(tailscale: str | None, port: int, phone) -> None:
    """Tell the phone which address can open the microphone."""
    if phone.ready and phone.origin:
        print(f"Phone {phone.origin}/", flush=True)
        print("On the phone, open that https address and add it to the home screen.", flush=True)
        print("The microphone works on that page. An http bookmark will not.", flush=True)
        return
    if tailscale:
        print(f"Phone http://{tailscale}:{port}/", flush=True)
        if phone.hint:
            print(phone.hint, flush=True)
        else:
            print("On the phone, add that page to the home screen. It uses the PasteIt icon.", flush=True)
        return
    print("Tailscale address not found. The studio is on this machine only.", flush=True)


def _open_when_ready(
    server: uvicorn.Server,
    url: str,
    profile: Path,
    launched: list[subprocess.Popen],
) -> None:
    """Wait until uvicorn is accepting, then open the studio window.

    Closing that window sets server.should_exit so the process leaves
    with the window instead of staying up in the background.
    """
    for _ in range(100):
        if server.started:
            process = open_studio_window(url, profile, launched)
            watch_studio_window(lambda: setattr(server, "should_exit", True), process)
            return
        time.sleep(0.05)


if __name__ == "__main__":
    sys.exit(main())
