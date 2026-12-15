"""Start the studio and open it in its own window."""

from __future__ import annotations

import argparse
import logging
import sys
import threading
import time
from pathlib import Path

import uvicorn

from pasteit import __version__
from pasteit.api import create_app
from pasteit.data import DEFAULT_DATA_DIR, ensure_data_dir
from pasteit.launch import open_studio_window, studio_is_running
from pasteit.net import listen_hosts, listen_sockets, tailscale_ipv4


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PasteIt Studio")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="Studio data directory")
    parser.add_argument("--port", type=int, default=8000, help="Port for the studio (default 8000)")
    parser.add_argument("--no-open", action="store_true", help="Do not open the PasteIt window")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    data_dir = ensure_data_dir(args.data_dir)
    tailscale = tailscale_ipv4()
    url = f"http://127.0.0.1:{args.port}/"
    profile = data_dir / "app-window"

    if studio_is_running(args.port):
        print(f"PasteIt Studio is already running at {url}", flush=True)
        if tailscale:
            print(f"Phone http://{tailscale}:{args.port}/", flush=True)
        if not args.no_open:
            open_studio_window(url, profile)
        return 0

    hosts = listen_hosts(tailscale)
    sockets = listen_sockets(hosts, args.port)
    app = create_app(data_dir)
    config = uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="info")
    server = uvicorn.Server(config)

    print(f"PasteIt Studio {__version__}", flush=True)
    print(f"Studio {url}", flush=True)
    if tailscale:
        print(f"Phone http://{tailscale}:{args.port}/", flush=True)
        print("On the phone, add that page to the home screen. It uses the PasteIt icon.", flush=True)
    else:
        print("Tailscale address not found. The studio is on this machine only.", flush=True)
    print(f"Data {data_dir}", flush=True)

    if not args.no_open:
        threading.Thread(
            target=_open_when_ready,
            args=(server, url, profile),
            name="pasteit-window",
            daemon=True,
        ).start()

    server.run(sockets=sockets)
    return 0


def _open_when_ready(server: uvicorn.Server, url: str, profile: Path) -> None:
    for _ in range(100):
        if server.started:
            open_studio_window(url, profile)
            return
        time.sleep(0.05)


if __name__ == "__main__":
    sys.exit(main())
