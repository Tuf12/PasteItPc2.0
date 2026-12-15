"""Bind the studio to this machine and the Tailscale interface only."""

from __future__ import annotations

import ipaddress
import re
import socket
import subprocess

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
    """Listening sockets. Caller owns them until the server takes over."""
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
