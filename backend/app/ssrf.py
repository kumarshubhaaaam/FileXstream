"""SSRF-safe URL validation and fetching.

Every hop (including redirects) is re-validated, DNS is resolved once, all resolved
addresses must be public, and the connection is pinned to the validated IP so a DNS
rebinding race cannot swap it for an internal address.
"""
import asyncio
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit

import httpx

from .config import settings


class UnsafeURL(Exception):
    pass


def _is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    return addr.is_global


async def validate_url(raw: str) -> tuple[str, str, list[str]]:
    """Return (normalized_url, hostname, [safe ip addresses]) or raise UnsafeURL."""
    raw = (raw or "").strip()
    if len(raw) > 2048:
        raise UnsafeURL("Link is too long")
    parts = urlsplit(raw)
    if parts.scheme not in ("http", "https"):
        raise UnsafeURL("Only http(s) links are supported")
    if parts.username or parts.password:
        raise UnsafeURL("Links with embedded credentials are not allowed")
    host = parts.hostname
    if not host:
        raise UnsafeURL("Invalid link")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if port not in settings.allowed_ports:
        raise UnsafeURL("This port is not allowed")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise UnsafeURL("Could not resolve this host")
    ips = list({i[4][0] for i in infos})
    if not ips:
        raise UnsafeURL("Could not resolve this host")
    if not settings.allow_private_targets and not all(_is_public(ip) for ip in ips):
        raise UnsafeURL("This address is not allowed")
    return raw, host, ips


async def safe_request(method: str, url: str, headers: dict | None = None, timeout: float | None = None,
                       read_limit: int = 0) -> tuple[httpx.Response, bytes, str]:
    """Perform a request with manual, validated redirects.

    Returns (response, first `read_limit` bytes of body, final_url). The body is streamed and
    truncated, never fully downloaded.
    """
    timeout = timeout or settings.probe_timeout
    current = url
    for _ in range(settings.max_redirects + 1):
        current, host, ips = await validate_url(current)
        parts = urlsplit(current)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        ip = ips[0]
        ip_host = f"[{ip}]" if ":" in ip else ip
        pinned = parts._replace(netloc=f"{ip_host}:{port}").geturl()
        hdrs = {"Host": parts.netloc.split("@")[-1], "User-Agent": "FileXStrem/1.0", **(headers or {})}
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=False, trust_env=False,
                                     verify=True) as client:
            req = client.build_request(method, pinned, headers=hdrs,
                                       extensions={"sni_hostname": host})
            resp = await client.send(req, stream=True)
            try:
                if resp.is_redirect and resp.headers.get("location"):
                    current = urljoin(current, resp.headers["location"])
                    continue
                body = b""
                if read_limit:
                    async for chunk in resp.aiter_bytes():
                        body += chunk
                        if len(body) >= read_limit:
                            body = body[:read_limit]
                            break
                return resp, body, current
            finally:
                await resp.aclose()
    raise UnsafeURL("Too many redirects")
