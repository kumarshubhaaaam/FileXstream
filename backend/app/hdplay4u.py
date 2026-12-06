"""HDPlay4u provider: official API (JSON -> HLS/MP4 for the app's own player) or official embed URL.

Disabled until configured. If neither an API nor an embed template is set, or the title has no authorized playback,
a clear "unsupported" error is returned; nothing is scraped, proxied or worked around. All requests use the
SSRF-safe client and every URL handed to the browser is validated. Video bytes never pass through this server.
"""
import json
import time
from urllib.parse import urlsplit

from .config import settings
from .hdplay4u_core import HDError, Target, build_url, frame_blocked, host_matches, parse_api, parse_meta, parse_target
from .ssrf import UnsafeURL, safe_request, validate_url

_cache: dict[str, tuple[float, object]] = {}
_TTL = 90.0
NOT_CONFIGURED = "HDPlay4u playback is not available: no authorized API or embed is configured by the administrator"


def is_hdplay4u(host: str) -> bool:
    return host_matches(host, settings.hdplay4u_hosts)


def configured() -> bool:
    return bool(settings.hdplay4u_api_base and settings.hdplay4u_api_key) or bool(settings.hdplay4u_embed_movie) or bool(settings.hdplay4u_embed_episode)


def availability() -> dict:
    """Which kinds have an authorized source configured: an official API serves both, an embed template serves its own kind.
    The Popular Movies & Series pages only enable Watch for a kind that is True here."""
    api = bool(settings.hdplay4u_api_base and settings.hdplay4u_api_key)
    return {"movie": api or bool(settings.hdplay4u_embed_movie), "episode": api or bool(settings.hdplay4u_embed_episode)}


def embed_origins() -> list[str]:
    """Origins the CSP must allow in frame-src (only the administrator-configured embed hosts)."""
    out = []
    for tpl in (settings.hdplay4u_embed_movie, settings.hdplay4u_embed_episode):
        p = urlsplit(tpl.replace("{imdb}", "tt0000000").replace("{season}", "1").replace("{episode}", "1")) if tpl else None
        if p and p.scheme == "https" and p.hostname:
            o = f"https://{p.netloc}"
            if o not in out:
                out.append(o)
    return out


async def _api(t: Target) -> dict:
    tpl = settings.hdplay4u_api_episode if t.is_episode else settings.hdplay4u_api_movie
    url = settings.hdplay4u_api_base + build_url(tpl, t)
    try:
        resp, body, _ = await safe_request("GET", url, headers={"Accept": "application/json", settings.hdplay4u_key_header: settings.hdplay4u_api_key},
                                           timeout=10, read_limit=512 * 1024)
    except UnsafeURL as e:
        raise HDError(f"HDPlay4u API address blocked: {e}", "blocked")
    except Exception as e:  # class name only: the message could contain the URL
        raise HDError(f"HDPlay4u could not be reached ({type(e).__name__})", "unreachable")
    if resp.status_code in (404, 410):
        raise HDError("This title or episode is not available on HDPlay4u", "expired")
    if resp.status_code == 429:
        raise HDError("HDPlay4u is rate limiting requests, try again shortly", "rate_limited")
    if resp.status_code in (401, 403):
        raise HDError("The HDPlay4u API key was rejected", "forbidden")
    if resp.status_code >= 400:
        raise HDError(f"HDPlay4u returned an error (HTTP {resp.status_code})", "unreachable")
    try:
        return parse_api(json.loads(body), settings.hdplay4u_prefer)
    except (ValueError, UnicodeDecodeError):
        raise HDError("HDPlay4u returned an unexpected response", "malformed")


async def _embed(t: Target) -> str:
    tpl = settings.hdplay4u_embed_episode if t.is_episode else settings.hdplay4u_embed_movie
    if not tpl:
        kind = "series" if t.is_episode else "movie"
        raise HDError(f"HDPlay4u {kind} playback is not available: no embed URL is configured for {kind}s", "unsupported")
    url = build_url(tpl, t)
    if not url.lower().startswith("https://"):
        raise HDError("The configured HDPlay4u embed must be an https URL", "unsupported")
    try:
        await validate_url(url)
    except UnsafeURL as e:
        raise HDError(f"HDPlay4u embed address blocked: {e}", "blocked")
    if settings.hdplay4u_embed_check:
        try:  # first KB only. A definite "gone" answer, or a page that forbids framing, fails with the real reason.
            resp, _, _ = await safe_request("GET", url, headers={"Range": "bytes=0-1023"}, read_limit=1024)
        except Exception:
            resp = None  # unreachable probe: let the embed try
        if resp is not None:
            if resp.status_code in (404, 410):
                raise HDError("This title or episode is not available on HDPlay4u", "expired")
            why = frame_blocked(getattr(resp, "headers", {}), settings.public_url)
            if why:
                raise HDError(f"HDPlay4u does not allow its player to be embedded here ({why}). "
                              "An embed authorization from HDPlay4u is needed for this site", "forbidden")
    return url


async def _meta(url: str, strict: bool = True) -> dict:
    """Title/poster from the pasted page's own <head> (<=64 KB). 404/410 = the episode does not exist (strict only: the
    movie page address is not verified against the site, and the embed probe checks the real embed URL anyway).
    Never fails playback otherwise."""
    try:
        resp, body, _ = await safe_request("GET", url, headers={"Accept": "text/html"}, timeout=6, read_limit=65536)
    except Exception:
        return {}
    if resp.status_code in (404, 410) and strict:
        raise HDError("This title or episode is not available on HDPlay4u", "expired")
    if resp.status_code >= 400:
        return {}
    return parse_meta(body.decode("utf-8", "ignore"))


async def resolve_playback(url: str):
    """HDPlay4u link -> Playback. Raises HDError (mapped to ResolveError by providers)."""
    from .providers import Playback

    t = parse_target(url)
    if not configured():
        raise HDError(NOT_CONFIGURED, "unsupported")
    key = f"{t.imdb}:{t.season}:{t.episode}"
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < _TTL:
        return hit[1]
    meta = await _meta(url, strict=t.is_episode) if settings.hdplay4u_meta else {}
    api_err = None
    pb = None
    if settings.hdplay4u_api_base and settings.hdplay4u_api_key:
        try:
            r = await _api(t)
            try:
                await validate_url(r["stream"])
            except UnsafeURL as e:
                raise HDError(f"This video's stream address was blocked: {e}", "blocked")
            pb = Playback("hdplay4u", r["kind"], r["stream"], url, r["title"] or meta.get("title") or t.label, r["thumbnail"] or meta.get("thumbnail", ""), r["duration"],
                          r["stream"].startswith("http://"))
        except HDError as e:
            api_err = e
            if e.code in ("expired", "forbidden", "blocked") or not (settings.hdplay4u_embed_movie or settings.hdplay4u_embed_episode):
                raise  # a definite answer (or nothing to fall back to)
    if pb is None:
        try:
            src = await _embed(t)
        except HDError:
            if api_err:
                raise api_err
            raise
        pb = Playback("hdplay4u", "embed", src, url, meta.get("title") or t.label, meta.get("thumbnail", ""))
    if len(_cache) > 256:
        _cache.clear()
    _cache[key] = (time.monotonic(), pb)
    return pb
