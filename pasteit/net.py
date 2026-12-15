"""Bind the studio to this machine and the Tailscale interface only.

The server never listens on 0.0.0.0. Loopback is always included.
A phone on the same tailnet reaches the studio through the Tailscale
IPv4 address, which is added only when that interface is up.
"""

from __future__ import annotations

import ipaddress
import json
import re
import socket
import subprocess
from dataclasses import dataclass

_IPV4 = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")


def usable_bind_address(value: str) -> bool:
    """An address we may listen on. Loopback is added separately."""
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:
        return False
    if address.is_loopback or address.is_unspecified or address.is_multicast:
        return False
    return True


def ipv4_from_text(text: str) -> str | None:
    for match in _IPV4.findall(text or ""):
        if usable_bind_address(match):
            return match
    return None


def tailscale_ipv4() -> str | None:
    """The Tailscale IPv4 address, if the interface is up."""
    commands = (
        ["tailscale", "ip", "-4"],
        ["ip", "-4", "-o", "addr", "show", "dev", "tailscale0"],
    )
    for command in commands:
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        address = ipv4_from_text(completed.stdout)
        if address:
            return address
    return None


def listen_hosts(tailscale_ip: str | None = None) -> list[str]:
    hosts = ["127.0.0.1"]
    if tailscale_ip and usable_bind_address(tailscale_ip) and tailscale_ip not in hosts:
        hosts.append(tailscale_ip)
    return hosts


def listen_sockets(hosts: list[str], port: int) -> list[socket.socket]:
    """Listening sockets. Caller owns them until the server takes over.

    Sockets are marked inheritable because uvicorn is handed the list
    directly (see pasteit.__main__). One failed bind closes every
    socket already opened so a partial listen is not left behind.
    """
    sockets: list[socket.socket] = []
    for host in hosts:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, port))
            sock.listen(2048)
        except OSError as exc:
            sock.close()
            for opened in sockets:
                opened.close()
            raise SystemExit(f"Cannot listen on {host}:{port} ({exc.strerror})") from exc
        sock.set_inheritable(True)
        sockets.append(sock)
    return sockets


@dataclass(frozen=True)
class PhonePage:
    """How a phone on the tailnet should open the studio.

    ``ready`` means Tailscale is already serving that https origin.
    Android will not open the microphone on the plain http address.
    """

    origin: str | None
    ready: bool
    hint: str


def dns_name_from_status(payload: dict) -> str | None:
    """MagicDNS name from `tailscale status --json`, without the trailing dot."""
    name = str((payload.get("Self") or {}).get("DNSName") or "").strip().rstrip(".")
    if not name or any(mark in name for mark in (" ", "/", "\\")):
        return None
    return name


def serve_proxies_port(status: dict, local_port: int, https_port: int = 443) -> bool:
    """True when serve status proxies ``https_port`` to this machine's ``local_port``."""
    tcp = (status.get("TCP") or {}).get(str(https_port)) or {}
    if tcp.get("HTTPS") is not True:
        return False
    target = f"http://127.0.0.1:{local_port}"
    for key, site in (status.get("Web") or {}).items():
        host, separator, port_text = str(key).rpartition(":")
        if not separator or not host:
            port = 443
        elif port_text.isdigit():
            port = int(port_text)
        else:
            continue
        if port != https_port:
            continue
        handlers = (site or {}).get("Handlers") or {}
        for handler in handlers.values():
            if (handler or {}).get("Proxy") == target:
                return True
    return False


def _tailscale_json(args: list[str], timeout: float) -> dict | None:
    try:
        completed = subprocess.run(
            ["tailscale", *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    try:
        payload = json.loads(completed.stdout or "")
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def ensure_phone_https(local_port: int, https_port: int = 443) -> PhonePage:
    """Turn on Tailscale HTTPS for the studio when this user is allowed to.

    Leaves every other serve port alone. When serve is denied, ``hint``
    is the one command that publishes the microphone page.
    """
    status = _tailscale_json(["status", "--json"], timeout=3)
    name = dns_name_from_status(status or {})
    if not name:
        return PhonePage(None, False, "")
    origin = f"https://{name}" if https_port == 443 else f"https://{name}:{https_port}"
    if serve_proxies_port(_tailscale_json(["serve", "status", "--json"], timeout=3) or {}, local_port, https_port):
        return PhonePage(origin, True, "")
    try:
        subprocess.run(
            [
                "tailscale",
                "serve",
                "--bg",
                "--yes",
                f"--https={https_port}",
                f"http://127.0.0.1:{local_port}",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
    if serve_proxies_port(_tailscale_json(["serve", "status", "--json"], timeout=3) or {}, local_port, https_port):
        return PhonePage(origin, True, "")
    hint = (
        "The phone blocks the microphone on http. Run this once, then open "
        f"{origin}/ on the phone:\n"
        f"sudo tailscale serve --bg --yes --https={https_port} http://127.0.0.1:{local_port}"
    )
    return PhonePage(origin, False, hint)
