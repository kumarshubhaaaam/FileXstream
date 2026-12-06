"""SSRF-safe URL validation and fetching.

Every hop (including redirects) is re-validated, DNS is resolved once, all resolved
addresses must be public, and the connection is pinned to the validated IP so a DNS
rebinding race cannot swap it for an internal address.
"""
import asyncio
import ipaddress
import logging
import socket
import time
from urllib.parse import urljoin, urlsplit

import httpx

from .config import settings


log = logging.getLogger("filexstrem.ssrf")


class UnsafeURL(Exception):
    pass


def _is_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if getattr(addr, "ipv4_mapped", None):
        addr = addr.ipv4_mapped
    return addr.is_global


def _sorted_ips(ips) -> list[str]:
    """Unique IPs, IPv4 first (many servers have no IPv6 route)."""
    out = list(dict.fromkeys(ips))
    return sorted(out, key=lambda ip: ":" in ip)


async def _doh_lookup(host: str) -> list[str]:
    """Resolve A/AAAA through DNS-over-HTTPS (JSON API), ignoring the system resolver."""
    found: list[str] = []
    async with httpx.AsyncClient(timeout=4.0, trust_env=False, follow_redirects=False) as client:
        for rtype, code in (("A", 1), ("AAAA", 28)):
            for endpoint in settings.doh_endpoints:
                try:
                    r = await client.get(endpoint, params={"name": host, "type": rtype},
                                         headers={"accept": "application/dns-json"})
                    answers = r.json().get("Answer") or []
                except Exception:
                    continue
                for a in answers:
                    if a.get("type") == code:
                        try:
                            found.append(str(ipaddress.ip_address(str(a.get("data", "")).strip())))
                        except ValueError:
                            pass
                break  # first endpoint that answered wins
    return found


_DNS_TTL = 60.0
_dns_cache: dict[tuple[str, int], tuple[float, list[str]]] = {}


async def _resolve(host: str, port: int) -> list[str]:
    """Cached (60 s) wrapper: every request used to pay a fresh DNS lookup."""
    key = (host.lower(), port)
    hit = _dns_cache.get(key)
    if hit and time.monotonic() - hit[0] < _DNS_TTL:
        return list(hit[1])
    ips = await _resolve_uncached(host, port)
    if len(_dns_cache) > 512:
        _dns_cache.clear()
    _dns_cache[key] = (time.monotonic(), ips)
    return list(ips)


async def _resolve_uncached(host: str, port: int) -> list[str]:
    """Return public IPs for host, or raise UnsafeURL with the real reason."""
    try:
        literal = str(ipaddress.ip_address(host))
    except ValueError:
        literal = ""  # a hostname
    if literal:
        if settings.allow_private_targets or _is_public(literal):
            return [literal]
        raise UnsafeURL("This address is not allowed")
    sys_ips: list[str] = []
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
        sys_ips = _sorted_ips(i[4][0].split("%")[0] for i in infos)
    except socket.gaierror:
        pass
    if sys_ips and (settings.allow_private_targets or all(_is_public(ip) for ip in sys_ips)):
        return sys_ips
    if settings.doh_fallback:
        public = [ip for ip in await _doh_lookup(host) if _is_public(ip)]
        if public:
            log.warning("system DNS gave %s for %s; using DoH result %s", sys_ips or "no answer", host, public)
            return _sorted_ips(public)
    if not sys_ips:
        raise UnsafeURL("Could not resolve this host (DNS failed)")
    log.warning("blocked %s: resolves to non-public address(es) %s and DoH found no public one", host, sys_ips)
    raise UnsafeURL("This host resolves to a private/non-public address (check the server's DNS)")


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
    ips = await _resolve(host, port)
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
        hdrs = {"Host": parts.netloc.split("@")[-1], "User-Agent": "FileXStream/1.0", **(headers or {})}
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
