"""SaveFiles integration (official API, https://savefiles.com/api.html), API only.

The admin pastes the API key in /admin -> SaveFiles. It is stored encrypted in MongoDB (Fernet, derived from
SECRET_KEY) and never sent to the browser. A pasted SaveFiles link is turned into a direct HLS/MP4 URL which the
app's own player plays, so the user's phone loads the video straight from SaveFiles' servers.
All requests use the SSRF-safe client.
"""
import asyncio
import base64
import hashlib
import json
import time
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken

from .config import settings
from .db import get_db
from .savefiles_core import (SFError, check_playable, extract_code, mask_key, parse_delivery, parse_envelope,
                             parse_file_info, pick_stream, redact)
from .ssrf import UnsafeURL, safe_request, validate_url

_cache: tuple[float, dict] | None = None
_pb_cache: dict[str, tuple[float, object]] = {}
_PB_TTL = 90.0  # direct links stay valid far longer; reopening/retrying a video skips both API calls


def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("savefiles-key:" + settings.secret_key).encode()).digest()))


def _decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return ""  # SECRET_KEY changed: enter the key again


async def load_config(fresh: bool = False) -> dict:
    global _cache
    if not fresh and _cache and time.monotonic() - _cache[0] < 5:
        return _cache[1]
    doc = await get_db().integrations.find_one({"_id": "savefiles"}) or {}
    saved = _decrypt(doc["api_key_enc"]) if doc.get("api_key_enc") else ""
    cfg = {"api_key": saved or settings.savefiles_api_key, "key_source": "admin" if saved else ("env" if settings.savefiles_api_key else "none"),
           "status": doc.get("status") or {"state": "untested", "at": None, "message": ""}}
    _cache = (time.monotonic(), cfg)
    return cfg


async def public_config() -> dict:
    cfg = await load_config(fresh=True)
    return {"api_key_masked": mask_key(cfg["api_key"]), "key_source": cfg["key_source"], "status": cfg["status"]}


async def save_key(key: str | None, clear: bool) -> dict:
    global _cache
    _pb_cache.clear()
    ops: dict = {}
    if key:
        ops["$set"] = {"api_key_enc": _fernet().encrypt(key.strip().encode()).decode(), "status": {"state": "untested", "at": None, "message": ""}}
    elif clear:
        ops["$unset"] = {"api_key_enc": ""}
        ops["$set"] = {"status": {"state": "untested", "at": None, "message": ""}}
    if ops:
        await get_db().integrations.update_one({"_id": "savefiles"}, ops, upsert=True)
    _cache = None
    return await public_config()


async def _set_status(state: str, message: str, key: str) -> None:
    global _cache
    await get_db().integrations.update_one(
        {"_id": "savefiles"}, {"$set": {"status": {"state": state, "at": time.time(), "message": redact(message, key)}}}, upsert=True)
    _cache = None


def _url(key: str, path_tpl: str, code: str = "") -> str:
    path = path_tpl.replace("{code}", quote(code, safe=""))
    base, p = urlsplit(settings.savefiles_api_base), urlsplit(path)
    q = dict(parse_qsl(p.query, keep_blank_values=True))
    q[settings.savefiles_key_param] = key
    return urlunsplit((base.scheme, base.netloc, base.path.rstrip("/") + p.path, urlencode(q), ""))


async def _get(key: str, path_tpl: str, code: str = ""):
    if not key:
        raise SFError("SaveFiles playback is not configured by the administrator", "unconfigured")
    try:
        resp, body, _ = await safe_request("GET", _url(key, path_tpl, code), headers={"Accept": "application/json"},
                                           timeout=10, read_limit=512 * 1024)
    except UnsafeURL as e:  # reason only (no URL, no key)
        raise SFError(f"SaveFiles API address blocked: {e}", "blocked")
    except httpx.TimeoutException:
        raise SFError("SaveFiles took too long to respond", "timeout")
    except Exception as e:  # class name only: the message could contain the URL (and key)
        raise SFError(f"SaveFiles could not be reached ({type(e).__name__})", "unreachable")
    html = body.lstrip()[:1] == b"<"
    if resp.status_code == 429:
        raise SFError("SaveFiles is rate limiting requests, try again shortly", "rate_limited")
    if resp.status_code in (401, 403):
        if html:
            raise SFError(f"SaveFiles' protection blocked the request (HTTP {resp.status_code})", "provider_blocked")
        raise SFError("The SaveFiles API key was rejected", "invalid_key")
    if resp.status_code >= 500:
        raise SFError(f"SaveFiles returned an error (HTTP {resp.status_code})", "unreachable")
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise SFError("SaveFiles returned an unexpected response", "malformed")


async def test_connection() -> dict:
    key = (await load_config(fresh=True))["api_key"]
    try:
        parse_envelope(await _get(key, settings.savefiles_account_path))
    except SFError as e:
        await _set_status("error", e.message, key)
        return {"ok": False, "message": e.message}
    await _set_status("ok", "Connected", key)
    return {"ok": True, "message": "Connected"}


async def resolve_playback(url: str):
    """Pasted SaveFiles link -> direct HLS/MP4 URL for the app's own player. Raises SFError."""
    from .providers import Playback  # providers imports this module lazily

    key = (await load_config())["api_key"]
    if not key:
        raise SFError("SaveFiles playback is not configured by the administrator", "unconfigured")
    code = extract_code(url)
    hit = _pb_cache.get(code)
    if hit and time.monotonic() - hit[0] < _PB_TTL:
        return hit[1]
    fields = {"title": settings.savefiles_field_title, "thumb": settings.savefiles_field_thumb,
              "duration": settings.savefiles_field_duration}
    try:
        # both API calls at once (was sequential: two full round trips before playback could start)
        info_raw, play_raw = await asyncio.gather(_get(key, settings.savefiles_info_path, code),
                                                  _get(key, settings.savefiles_play_path, code), return_exceptions=True)
        if isinstance(info_raw, BaseException):
            raise info_raw
        info = parse_file_info(info_raw, fields, code)
        check_playable(info)
        if isinstance(play_raw, BaseException):
            raise play_raw
        delivery = parse_delivery(play_raw)
    except SFError as e:
        if e.code in ("invalid_key", "unreachable", "timeout", "provider_blocked", "malformed", "rate_limited"):
            await _set_status("error", e.message, key)  # shows in the admin page
        raise
    stream, kind = pick_stream(delivery, settings.savefiles_prefer)
    try:
        await validate_url(stream)
    except UnsafeURL as e:
        raise SFError(f"This video's stream address was blocked: {e}", "blocked")
    pb = Playback("savefiles", kind, stream, url, info["title"] or "SaveFiles video",
                  delivery["thumbnail"] or info["thumbnail"], delivery["duration"] or info["duration"],
                  stream.startswith("http://"))
    if len(_pb_cache) > 256:
        _pb_cache.clear()
    _pb_cache[code] = (time.monotonic(), pb)
    return pb
