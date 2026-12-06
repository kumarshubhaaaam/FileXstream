"""SaveFiles integration (official API, https://savefiles.com/api.html).

* Runtime configuration lives in MongoDB (`integrations` collection) so the administrator can change it from
  /admin without touching the VPS environment. The API key is stored encrypted (Fernet, derived from SECRET_KEY)
  and is never returned by any endpoint; environment variables are only the defaults.
* Metadata (/file/info) and authorized playback (delivery endpoint) are separate requests.
* Only videos the administrator explicitly approved are streamed, and the content checks run on every playback.
* Every outbound request goes through the SSRF-safe client (public IPs only, pinned connection, validated redirects).
"""
import base64
import hashlib
import json
import time
from datetime import datetime, timezone
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

import httpx
from cryptography.fernet import Fernet, InvalidToken

from .config import settings
from .db import get_db
from .savefiles_core import (DEFAULT_MODERATION, SFError, check_eligibility, extract_code, mask_key, parse_delivery,
                             parse_envelope, parse_file_info, pick_stream, redact)
from .ssrf import UnsafeURL, safe_request, validate_url

CFG_ID = "savefiles"
READ_LIMIT = 512 * 1024
TIMEOUT = 10
INFO_TTL = 60  # seconds a parsed /file/info result is reused

_cfg_cache: tuple[float, dict] | None = None
_info_cache: dict[str, tuple[float, dict]] = {}


# ------------------------------------------------------------------ key encryption
def _fernet() -> Fernet:
    digest = hashlib.sha256(("savefiles-key:" + settings.secret_key).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def _encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def _decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return ""  # SECRET_KEY changed: treated as "no key saved"


# ------------------------------------------------------------------ configuration
async def load_config(fresh: bool = False) -> dict:
    """Effective configuration: admin-saved values override the environment defaults."""
    global _cfg_cache
    if not fresh and _cfg_cache and time.monotonic() - _cfg_cache[0] < 5:
        return _cfg_cache[1]
    doc = await get_db().integrations.find_one({"_id": CFG_ID}) or {}
    saved_key = _decrypt(doc["api_key_enc"]) if doc.get("api_key_enc") else ""
    key = saved_key or settings.savefiles_api_key
    cfg = {
        "enabled": bool(doc["enabled"]) if "enabled" in doc else bool(key),
        "mode": doc.get("mode") or settings.savefiles_mode,
        "embed_template": doc.get("embed_template") or settings.savefiles_embed_template,
        "api_key": key,
        "key_source": "admin" if saved_key else ("env" if key else "none"),
        "api_base": (doc.get("api_base") or settings.savefiles_api_base).rstrip("/"),
        "info_path": doc.get("info_path") or settings.savefiles_info_path,
        "play_path": doc.get("play_path") or settings.savefiles_play_path,
        "account_path": doc.get("account_path") or settings.savefiles_account_path,
        "auth_mode": doc.get("auth_mode") or settings.savefiles_auth_mode,
        "key_param": doc.get("key_param") or settings.savefiles_key_param,
        "field_title": doc.get("field_title") or settings.savefiles_field_title,
        "field_thumb": doc.get("field_thumb") or settings.savefiles_field_thumb,
        "field_duration": doc.get("field_duration") or settings.savefiles_field_duration,
        "moderation": {**DEFAULT_MODERATION, "require_approval": settings.savefiles_require_approval,
                       "allow_unverified": settings.savefiles_allow_unverified, **(doc.get("moderation") or {})},
        "status": doc.get("status") or {"state": "untested", "checked_at": None, "message": ""},
        "last_success": doc.get("last_success"),
    }
    _cfg_cache = (time.monotonic(), cfg)
    return cfg


def _api_ok(cfg: dict) -> bool:
    return bool(cfg["api_key"] and cfg["api_base"] and cfg["info_path"] and cfg["play_path"])


def is_configured(cfg: dict) -> bool:
    if not cfg["enabled"]:
        return False
    embed = bool(cfg["embed_template"])
    return {"embed": embed, "api": _api_ok(cfg)}.get(cfg["mode"], _api_ok(cfg) or embed)


# Problems with the provider/network (not with the content): in "auto" mode these fall back to the embed player.
FALLBACK_CODES = {"unreachable", "timeout", "malformed", "rate_limited", "invalid_key", "provider_blocked",
                  "unconfigured", "unavailable", "blocked"}


def embed_url(cfg: dict, code: str) -> str:
    url = cfg["embed_template"].replace("{code}", quote(code, safe=""))
    u = urlsplit(url)
    if u.scheme != "https" or (u.hostname or "").lower() not in settings.savefiles_embed_hosts:
        raise SFError("The embed address is not allowed (see SAVEFILES_EMBED_HOSTS)", "blocked")
    return url


def public_config(cfg: dict) -> dict:
    """Admin-facing view of the configuration: the key is masked, never included."""
    out = {k: v for k, v in cfg.items() if k != "api_key"}
    out["api_key_masked"] = mask_key(cfg["api_key"])
    out["configured"] = is_configured(cfg)
    return out


async def save_config(patch: dict, new_key: str | None = None, clear_key: bool = False) -> dict:
    global _cfg_cache
    update: dict = {k: v for k, v in patch.items() if v is not None}
    if new_key:
        update["api_key_enc"] = _encrypt(new_key.strip())
        update["status"] = {"state": "untested", "checked_at": None, "message": ""}
    ops: dict = {"$set": update}
    if clear_key:
        ops["$unset"] = {"api_key_enc": ""}
        update["status"] = {"state": "untested", "checked_at": None, "message": ""}
    if update:
        await get_db().integrations.update_one({"_id": CFG_ID}, ops, upsert=True)
    _cfg_cache = None
    _info_cache.clear()
    return await load_config(fresh=True)


# ------------------------------------------------------------------ logging
async def _log(op: str, ok: bool, cfg: dict, code: str = "", message: str = "", file_code: str = "") -> None:
    db = get_db()
    now = time.time()
    try:
        if ok:
            await db.integrations.update_one({"_id": CFG_ID}, {"$set": {"last_success": {"at": now, "op": op, "file_code": file_code}}}, upsert=True)
        else:
            await db.integration_logs.insert_one({
                "provider": "savefiles", "op": op, "ok": False, "code": code,
                "message": redact(message, cfg.get("api_key", "")), "file_code": file_code,
                "created_at": now, "created_dt": datetime.now(timezone.utc)})
    except Exception:  # logging must never break playback
        pass


# ------------------------------------------------------------------ API client
def _build_request(cfg: dict, path_tpl: str, code: str | None) -> tuple[str, dict]:
    path = path_tpl.replace("{code}", quote(code or "", safe=""))
    base, p = urlsplit(cfg["api_base"]), urlsplit(path)
    query = dict(parse_qsl(p.query, keep_blank_values=True))
    headers = {"Accept": "application/json"}
    if cfg["auth_mode"] == "bearer":
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    elif cfg["auth_mode"] == "header":
        headers[cfg["key_param"]] = cfg["api_key"]
    else:
        query[cfg["key_param"]] = cfg["api_key"]
    url = urlunsplit((base.scheme, base.netloc, base.path.rstrip("/") + p.path, urlencode(query), ""))
    return url, headers


async def _fetch_json(cfg: dict, path_tpl: str, code: str | None = None):
    if not cfg["api_key"]:
        raise SFError("SaveFiles playback is not configured by the administrator", "unconfigured")
    url, headers = _build_request(cfg, path_tpl, code)
    try:
        resp, body, _ = await safe_request("GET", url, headers=headers, timeout=TIMEOUT, read_limit=READ_LIMIT)
    except UnsafeURL:
        raise SFError("The SaveFiles API address is not allowed", "blocked")
    except httpx.TimeoutException:
        raise SFError("SaveFiles took too long to respond", "timeout")
    except Exception as e:
        # type name only (never the message, which could contain the URL/key) so the admin can diagnose
        raise SFError(f"SaveFiles could not be reached ({type(e).__name__})", "unreachable")
    html = body.lstrip()[:1] == b"<"
    if resp.status_code == 429:
        raise SFError("SaveFiles is rate limiting requests, try again shortly", "rate_limited")
    if resp.status_code in (401, 403):
        if html:
            raise SFError(f"Request blocked by SaveFiles' protection (HTTP {resp.status_code}, HTML page)", "provider_blocked")
        raise SFError("The SaveFiles API key was rejected", "invalid_key")
    if resp.status_code >= 500:
        raise SFError(f"SaveFiles returned an error (HTTP {resp.status_code})", "unreachable")
    if len(body) >= READ_LIMIT:
        raise SFError("SaveFiles returned an unexpected response", "malformed")
    try:
        return json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise SFError("SaveFiles returned an unexpected response", "malformed")


async def _guarded(cfg: dict, op: str, path_tpl: str, code: str | None, parser):
    """Fetch + parse; record success/failure (credentials redacted) and re-raise failures."""
    try:
        result = parser(await _fetch_json(cfg, path_tpl, code))
    except SFError as e:
        await _log(op, False, cfg, e.code, e.message, code or "")
        raise
    except Exception as e:  # defensive: a parser bug must not surface raw internals
        await _log(op, False, cfg, "malformed", f"{type(e).__name__}", code or "")
        raise SFError("SaveFiles returned an unexpected response", "malformed")
    await _log(op, True, cfg, file_code=code or "")
    return result


def _fields(cfg: dict) -> dict:
    return {"title": cfg["field_title"], "thumb": cfg["field_thumb"], "duration": cfg["field_duration"]}


async def fetch_file_info(cfg: dict, code: str, fresh: bool = False) -> dict:
    hit = _info_cache.get(code)
    if hit and not fresh and time.monotonic() - hit[0] < INFO_TTL:
        return hit[1]
    info = await _guarded(cfg, "file/info", cfg["info_path"], code, lambda d: parse_file_info(d, _fields(cfg), code))
    if len(_info_cache) > 2000:
        _info_cache.clear()
    _info_cache[code] = (time.monotonic(), info)
    return info


async def test_connection() -> dict:
    """Verify credentials with GET /account/info (HTTP status and JSON status are both checked)."""
    global _cfg_cache
    cfg = await load_config(fresh=True)
    state, message, code = "ok", "Connection successful", ""
    if not cfg["api_key"]:
        state, message, code = "error", "No API key saved", "unconfigured"
    else:
        try:
            await _guarded(cfg, "account/info", cfg["account_path"], None, parse_envelope)
        except SFError as e:
            state, message, code = "error", e.message, e.code
    await get_db().integrations.update_one(
        {"_id": CFG_ID}, {"$set": {"status": {"state": state, "checked_at": time.time(), "message": message}}}, upsert=True)
    _cfg_cache = None
    return {"ok": state == "ok", "message": message, "code": code}


# ------------------------------------------------------------------ approved videos
def _video_out(d: dict) -> dict:
    d = dict(d)
    d["id"] = d.pop("_id")
    return d


async def list_videos() -> list[dict]:
    rows = await get_db().savefiles_videos.find().sort("added_at", -1).to_list(500)
    return [_video_out(r) for r in rows]


async def _verify(cfg: dict, code: str):
    """Return the live file info, or None when only the embed fallback is possible (video stays unverified)."""
    if cfg["mode"] == "embed":
        return None
    try:
        return await fetch_file_info(cfg, code, fresh=True)
    except SFError as e:
        if cfg["mode"] == "auto" and cfg["embed_template"] and e.code in FALLBACK_CODES:
            return None
        raise


async def add_video(link: str, title: str = "") -> dict:
    """Register a video. It is never streamable until approved. Without API verification it is marked unverified."""
    cfg = await load_config(fresh=True)
    if not is_configured(cfg):
        raise SFError("SaveFiles playback is not configured by the administrator", "unconfigured")
    code = extract_code(link)
    info = await _verify(cfg, code)
    db = get_db()
    prev = await db.savefiles_videos.find_one({"_id": code}) or {}
    now = time.time()
    if info is None:
        status = "approved" if prev.get("status") == "approved" else "pending"
        doc = {"file_code": code, "title": title.strip()[:200] or prev.get("title", ""), "thumbnail": prev.get("thumbnail", ""),
               "duration": prev.get("duration", 0), "status": status, "verified": False, "checked_at": now,
               "reason": "Not verified by the API. Review the video yourself before approving"}
    else:
        status, reason = "pending", ""
        try:
            check_eligibility(info, cfg["moderation"])
            if prev.get("status") == "approved":
                status = "approved"
        except SFError as e:
            status, reason = "rejected", e.message
        doc = {"file_code": code, "title": info["title"], "thumbnail": info["thumbnail"], "duration": info["duration"],
               "status": status, "verified": True, "reason": reason, "checked_at": now}
    await db.savefiles_videos.update_one({"_id": code}, {"$set": doc, "$setOnInsert": {"added_at": now}}, upsert=True)
    return _video_out(await db.savefiles_videos.find_one({"_id": code}))


async def set_approval(code: str, approve: bool) -> dict:
    db = get_db()
    doc = await db.savefiles_videos.find_one({"_id": code})
    if not doc:
        raise SFError("Video not found", "expired")
    now = time.time()
    if not approve:
        await db.savefiles_videos.update_one({"_id": code}, {"$set": {"status": "pending", "reason": "Approval revoked"}})
    else:
        cfg = await load_config(fresh=True)
        info = await _verify(cfg, code)  # re-verify right before approving (None = embed-only, unverified)
        if info is None:
            await db.savefiles_videos.update_one({"_id": code}, {"$set": {
                "status": "approved", "verified": False, "reason": "Approved without API verification",
                "approved_at": now, "checked_at": now}})
        else:
            try:
                check_eligibility(info, cfg["moderation"])
            except SFError as e:
                await db.savefiles_videos.update_one({"_id": code}, {"$set": {"status": "rejected", "reason": e.message, "checked_at": now}})
                raise
            await db.savefiles_videos.update_one(
                {"_id": code}, {"$set": {"status": "approved", "verified": True, "reason": "", "approved_at": now, "checked_at": now,
                                         "title": info["title"], "thumbnail": info["thumbnail"], "duration": info["duration"]}})
    return _video_out(await db.savefiles_videos.find_one({"_id": code}))


async def delete_video(code: str) -> None:
    await get_db().savefiles_videos.delete_one({"_id": code})


async def list_logs(limit: int = 100) -> list[dict]:
    rows = await get_db().integration_logs.find({"provider": "savefiles"}).sort("created_at", -1).to_list(min(limit, 300))
    return [{"id": str(r["_id"]), **{k: r.get(k) for k in ("created_at", "op", "code", "message", "file_code")}} for r in rows]


# ------------------------------------------------------------------ playback
def _embed_playback(cfg: dict, doc: dict | None, url: str, code: str):
    from .providers import Playback

    doc = doc or {}
    return Playback("savefiles", "embed", embed_url(cfg, code), url, doc.get("title") or "SaveFiles video",
                    doc.get("thumbnail", ""), float(doc.get("duration") or 0))


async def resolve_playback(url: str):
    """Resolve a pasted SaveFiles link. By default only admin-approved videos play; the admin can turn approval
    off. Without approval the API content checks (adult/private/premium) still run, and a video the API cannot
    verify only plays if `allow_unverified` is on. Raises SFError."""
    cfg = await load_config()
    if not is_configured(cfg):
        raise SFError("SaveFiles playback is not configured by the administrator", "unconfigured")
    mod = cfg["moderation"]
    code = extract_code(url)
    doc = await get_db().savefiles_videos.find_one({"_id": code})
    if mod["require_approval"]:
        if not doc or doc.get("status") != "approved":
            raise SFError("This SaveFiles video has not been approved for streaming", "unapproved")
    elif doc and doc.get("status") == "rejected":
        raise SFError(doc.get("reason") or "This video is not available (content policy)", "prohibited")
    trusted = bool(doc and doc.get("status") == "approved")  # admin vouched for it, so unverified embed is fine
    can_embed = trusted or mod["allow_unverified"]

    if cfg["mode"] == "embed":
        if not can_embed:
            raise SFError("This video could not be verified and cannot be played", "unverified")
        return _embed_playback(cfg, doc, url, code)
    try:
        return await _api_playback(cfg, doc or {}, url, code)
    except SFError as e:
        if cfg["mode"] == "auto" and cfg["embed_template"] and e.code in FALLBACK_CODES:
            await _log("embed-fallback", False, cfg, e.code, e.message, code)
            if not can_embed:
                raise SFError("This video could not be verified and cannot be played", "unverified")
            return _embed_playback(cfg, doc, url, code)
        raise


async def _api_playback(cfg: dict, doc: dict, url: str, code: str):
    from .providers import Playback  # local import: providers imports this module lazily

    if not _api_ok(cfg):
        raise SFError("SaveFiles playback is not configured by the administrator", "unconfigured")
    # Content checks run on every playback, against live provider data.
    info = await fetch_file_info(cfg, code)
    try:
        check_eligibility(info, cfg["moderation"])
    except SFError as e:
        if e.code in ("prohibited", "unverified", "expired", "forbidden"):
            await get_db().savefiles_videos.update_one({"_id": code}, {"$set": {"status": "rejected", "reason": e.message}})
            _info_cache.pop(code, None)
        raise

    delivery = await _guarded(cfg, "delivery", cfg["play_path"], code, parse_delivery)
    stream, kind = pick_stream(delivery)
    try:
        await validate_url(stream)
    except UnsafeURL:
        raise SFError("This video's stream address is not allowed", "blocked")
    title = info["title"] or doc.get("title") or "SaveFiles video"
    thumb = delivery["thumbnail"] or info["thumbnail"]
    duration = delivery["duration"] or info["duration"]
    return Playback("savefiles", kind, stream, url, title, thumb, duration, stream.startswith("http://"))
