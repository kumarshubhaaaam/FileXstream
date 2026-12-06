"""Admin API (password login, signed bearer token)."""
import hmac
import os
import shutil
import time
from urllib.parse import urlsplit

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .config import settings
from .db import get_db, ping
from .providers import PROVIDERS
from .security import admin_required, issue_admin_token, rate_limit
from .settings_store import get_settings, update_settings

router = APIRouter(prefix="/api/admin")
START = time.time()
DAY = 86400


class Login(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=200)


@router.post("/login", dependencies=[rate_limit("admin-login", 8, 300)])
async def login(b: Login):
    if not settings.admin_password or not settings.secret_key:
        raise HTTPException(503, "Admin is not configured (set ADMIN_PASSWORD and SECRET_KEY)")
    ok = hmac.compare_digest(b.username, settings.admin_username) & hmac.compare_digest(b.password, settings.admin_password)
    if not ok:
        raise HTTPException(401, "Invalid credentials")
    return {"token": issue_admin_token(), "expires_in": settings.admin_token_ttl}


auth = [Depends(admin_required)]


def _id(doc: dict) -> dict:
    doc = dict(doc)
    doc["id"] = str(doc.pop("_id"))
    return doc


@router.get("/overview", dependencies=auth)
async def overview():
    db, now = get_db(), time.time()
    total = await db.users.count_documents({})
    dau = await db.users.count_documents({"last_seen": {"$gte": now - DAY}})
    mau = await db.users.count_documents({"last_seen": {"$gte": now - 30 * DAY}})
    new_7d = await db.users.count_documents({"created_at": {"$gte": now - 7 * DAY}})
    sess = {k: await db.sessions.count_documents({"created_at": {"$gte": now - d * DAY}})
            for k, d in (("today", 1), ("week", 7), ("month", 30))}
    by_provider = await db.sessions.aggregate([
        {"$match": {"created_at": {"$gte": now - 30 * DAY}}},
        {"$group": {"_id": "$provider", "sessions": {"$sum": 1}}}, {"$sort": {"sessions": -1}}]).to_list(20)
    fail_by_provider = await db.failures.aggregate([
        {"$match": {"created_at": {"$gte": now - 30 * DAY}}},
        {"$group": {"_id": "$provider", "failures": {"$sum": 1}}}]).to_list(20)
    fails = {(x["_id"] or "unknown"): x["failures"] for x in fail_by_provider}
    daily = await db.sessions.aggregate([
        {"$match": {"created_at": {"$gte": now - 14 * DAY}}},
        {"$group": {"_id": {"$dateToString": {"format": "%Y-%m-%d", "date": {"$toDate": {"$multiply": ["$created_at", 1000]}}}},
                    "sessions": {"$sum": 1}}}, {"$sort": {"_id": 1}}]).to_list(20)
    return {
        "users": {"total": total, "dau": dau, "mau": mau, "new_7d": new_7d},
        "sessions": sess,
        "providers": [{"provider": x["_id"], "sessions": x["sessions"], "failures": fails.get(x["_id"], 0)} for x in by_provider],
        "daily": [{"date": x["_id"], "sessions": x["sessions"]} for x in daily],
        "open_reports": await db.reports.count_documents({"status": "open"}),
        "failures_24h": await db.failures.count_documents({"created_at": {"$gte": now - DAY}}),
    }


@router.get("/failures", dependencies=auth)
async def failures(limit: int = 100):
    rows = await get_db().failures.find().sort("created_at", -1).to_list(min(limit, 300))
    return [_id(r) for r in rows]


# ------------------------------------------------------------------ users
@router.get("/users", dependencies=auth)
async def users(q: str = "", skip: int = 0, limit: int = 50):
    flt = {}
    if q:
        import re
        rx = re.escape(q)
        flt = {"$or": [{"username": {"$regex": rx, "$options": "i"}}, {"first_name": {"$regex": rx, "$options": "i"}}]}
        if q.isdigit():
            flt["$or"].append({"tg_id": int(q)})
    db = get_db()
    rows = await db.users.find(flt).sort("last_seen", -1).skip(max(skip, 0)).to_list(min(limit, 100))
    return {"total": await db.users.count_documents(flt), "items": [_id(r) for r in rows]}


class Ban(BaseModel):
    banned: bool


@router.put("/users/{tg_id}/ban", dependencies=auth)
async def ban(tg_id: int, b: Ban):
    r = await get_db().users.update_one({"tg_id": tg_id}, {"$set": {"banned": b.banned}})
    if not r.matched_count:
        raise HTTPException(404, "User not found")
    return {"ok": True}


@router.delete("/users/{tg_id}/data", dependencies=auth)
async def wipe_user_data(tg_id: int):
    db = get_db()
    await db.history.delete_many({"tg_id": tg_id})
    await db.saved.delete_many({"tg_id": tg_id})
    return {"ok": True}


# ------------------------------------------------------------------ settings
@router.get("/settings", dependencies=auth)
async def read_settings():
    s = await get_settings(fresh=True)
    s["provider_names"] = PROVIDERS
    return s


class ProviderToggle(BaseModel):
    enabled: bool


@router.put("/providers/{provider}", dependencies=auth)
async def toggle_provider(provider: str, b: ProviderToggle):
    if provider not in PROVIDERS:
        raise HTTPException(404, "Unknown provider")
    return await update_settings({f"providers.{provider}": b.enabled})


class Maintenance(BaseModel):
    enabled: bool
    message: str = Field("We'll be right back.", max_length=300)


@router.put("/maintenance", dependencies=auth)
async def maintenance(b: Maintenance):
    return await update_settings({"maintenance": b.enabled, "maintenance_message": b.message})


# ------------------------------------------------------------------ announcements
class AnnouncementIn(BaseModel):
    title: str = Field(max_length=120)
    body: str = Field(max_length=600)
    active: bool = True


@router.get("/announcements", dependencies=auth)
async def list_announcements():
    rows = await get_db().announcements.find().sort("created_at", -1).to_list(100)
    return [_id(r) for r in rows]


@router.post("/announcements", dependencies=auth)
async def create_announcement(b: AnnouncementIn):
    r = await get_db().announcements.insert_one({**b.model_dump(), "created_at": time.time()})
    return {"id": str(r.inserted_id)}


@router.put("/announcements/{aid}", dependencies=auth)
async def update_announcement(aid: str, b: AnnouncementIn):
    await get_db().announcements.update_one({"_id": ObjectId(aid)}, {"$set": b.model_dump()})
    return {"ok": True}


@router.delete("/announcements/{aid}", dependencies=auth)
async def delete_announcement(aid: str):
    await get_db().announcements.delete_one({"_id": ObjectId(aid)})
    return {"ok": True}


# ------------------------------------------------------------------ moderation
@router.get("/reports", dependencies=auth)
async def reports(status: str = "open"):
    flt = {} if status == "all" else {"status": status}
    rows = await get_db().reports.find(flt).sort("created_at", -1).to_list(200)
    return [_id(r) for r in rows]


class Resolution(BaseModel):
    action: str = Field(pattern="^(dismiss|block_video|block_host)$")


@router.put("/reports/{rid}", dependencies=auth)
async def resolve_report(rid: str, b: Resolution):
    db = get_db()
    rep = await db.reports.find_one({"_id": ObjectId(rid)})
    if not rep:
        raise HTTPException(404, "Report not found")
    s = await get_settings(fresh=True)
    if b.action == "block_video":
        await update_settings({"blocked_keys": sorted(set(s["blocked_keys"]) | {rep["key"]})})
    elif b.action == "block_host":
        host = (urlsplit(rep["url"]).hostname or "").lower()
        if host:
            await update_settings({"blocked_hosts": sorted(set(s["blocked_hosts"]) | {host})})
    await db.reports.update_one({"_id": ObjectId(rid)}, {"$set": {"status": "resolved", "action": b.action, "resolved_at": time.time()}})
    return {"ok": True}


class Unblock(BaseModel):
    kind: str = Field(pattern="^(host|key)$")
    value: str


@router.post("/unblock", dependencies=auth)
async def unblock(b: Unblock):
    s = await get_settings(fresh=True)
    field = "blocked_hosts" if b.kind == "host" else "blocked_keys"
    return await update_settings({field: [x for x in s[field] if x != b.value]})


# ------------------------------------------------------------------ health
@router.get("/health", dependencies=auth)
async def health():
    import platform
    du = shutil.disk_usage("/")
    try:
        load = os.getloadavg()
    except OSError:
        load = (0, 0, 0)
    mem = {}
    try:
        with open("/proc/meminfo") as f:
            info = {l.split(":")[0]: int(l.split()[1]) for l in f if ":" in l}
        mem = {"total_mb": info["MemTotal"] // 1024, "available_mb": info["MemAvailable"] // 1024}
    except Exception:
        pass
    return {
        "database": await ping(), "uptime_s": int(time.time() - START),
        "load": load, "cpu_count": os.cpu_count(), "memory": mem,
        "disk": {"total_gb": round(du.total / 1e9, 1), "free_gb": round(du.free / 1e9, 1)},
        "python": platform.python_version(), "bot_mode": settings.bot_mode,
        "savefiles_configured": bool(settings.savefiles_api_base and settings.savefiles_api_key and settings.savefiles_info_path),
    }
