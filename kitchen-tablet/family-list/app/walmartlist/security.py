"""Access control: loopback and the configured LAN subnet only, plus Host checks."""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

import os
# Set WALMARTLIST_LAN_CIDR to your LAN (the default is a documentation-range EXAMPLE).
LAN_NETWORK = ipaddress.ip_network(os.environ.get("WALMARTLIST_LAN_CIDR", "198.51.100.0/24"))
MAX_BODY = 32_768

SECURITY_HEADERS_BASE = (
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
    ("X-Frame-Options", "DENY"),
    ("Permissions-Policy", "geolocation=(), microphone=(), camera=(), payment=()"),
    ("Cross-Origin-Resource-Policy", "same-origin"),
    ("Cross-Origin-Opener-Policy", "same-origin"),
    ("X-Robots-Tag", "noindex, nofollow"),
    ("Content-Language", "en"),
)

CSP = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self'; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "frame-src 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "worker-src 'self'; "
    "manifest-src 'self'"
)


def client_allowed(addr: str | None) -> bool:
    if not addr:
        return False
    text = addr.strip()
    if text.startswith("::ffff:"):
        text = text[7:]
    try:
        ip = ipaddress.ip_address(text)
    except ValueError:
        return False
    if ip.is_loopback:
        return True
    if ip.version == 4 and ip in LAN_NETWORK:
        return True
    return False


def current_lan_hosts() -> set[str]:
    hosts = {"localhost", "127.0.0.1"}
    hostname = socket.gethostname().strip().rstrip(".")
    if hostname:
        hosts.add(hostname.casefold())
        short = hostname.split(".")[0]
        hosts.add(short.casefold())
        hosts.add(f"{short.casefold()}.local")
    try:
        infos = socket.getaddrinfo(hostname, None, socket.AF_INET, socket.SOCK_STREAM)
    except OSError:
        infos = []
    for info in infos:
        ip = info[4][0]
        try:
            parsed = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if parsed in LAN_NETWORK:
            hosts.add(ip)
    # Also pick addresses from hostname-less interfaces via UDP connect trick.
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("198.51.100.1", 80))
            local = probe.getsockname()[0]
        finally:
            probe.close()
        if ipaddress.ip_address(local) in LAN_NETWORK:
            hosts.add(local)
    except OSError:
        pass
    return hosts


def host_allowed(value: str | None, port: int, extra_hosts: set[str] | None = None) -> bool:
    if not value:
        return False
    if any(ch in value for ch in "\r\n \t@%"):
        return False
    host = value.strip()
    if host.startswith("["):
        return False
    if host.count(":") > 1:
        return False
    if ":" in host:
        name, _, raw_port = host.partition(":")
        if raw_port != str(port) or not raw_port.isdigit():
            return False
    else:
        name = host
    if not name:
        return False
    allowed = current_lan_hosts()
    if extra_hosts:
        allowed |= {h.casefold() for h in extra_hosts}
    return name.casefold() in {h.casefold() for h in allowed}


def origin_allowed(value: str | None, port: int, extra_hosts: set[str] | None = None) -> bool:
    if not value:
        return False
    if any(ch in value for ch in "\r\n \t"):
        return False
    parsed = urlparse(value)
    if parsed.scheme != "http":
        return False
    if parsed.path not in {"", "/"} or parsed.params or parsed.query or parsed.fragment:
        # Origins should be scheme://host[:port] only. Some browsers send a
        # trailing slash; reject anything with a real path.
        if parsed.params or parsed.query or parsed.fragment or (parsed.path and parsed.path != "/"):
            return False
    host_header = parsed.netloc
    return host_allowed(host_header, port, extra_hosts)


def referer_allowed(value: str | None, port: int, extra_hosts: set[str] | None = None) -> bool:
    if not value:
        return False
    if any(ch in value for ch in "\r\n \t"):
        return False
    parsed = urlparse(value)
    if parsed.scheme != "http":
        return False
    return host_allowed(parsed.netloc, port, extra_hosts)


def mutation_origin_ok(
    origin: str | None,
    referer: str | None,
    port: int,
    extra_hosts: set[str] | None = None,
) -> bool:
    """Browsers send Origin or Referer on POST. curl usually sends neither.

    If either header is present it must match this app. Missing both is
    allowed so a LAN API client can mark items in-cart without extra headers.
    """
    if origin:
        return origin_allowed(origin, port, extra_hosts)
    if referer:
        return referer_allowed(referer, port, extra_hosts)
    return True


def security_headers(content_type: str, cache_control: str = "no-store") -> list[tuple[str, str]]:
    headers = [
        ("Content-Type", content_type),
        ("Content-Security-Policy", CSP),
        ("Cache-Control", cache_control),
    ]
    headers.extend(SECURITY_HEADERS_BASE)
    return headers
