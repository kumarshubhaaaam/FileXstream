"""Mini App user-facing API."""
import hashlib
import time
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import ads_core
from .config import settings
from .db import get_db
from .providers import PROVIDERS, ResolveError, resolve
from .security import current_user, rate_limit
from .settings_store import get_settings

router = APIRouter(prefix="/api")


def video_key(url: str) -> str:
    return hashlib.sha1(url.strip().encode()).hexdigest()[:20]


def _clean(doc: dict) -> dict:
    doc = dict(doc)
    doc.pop("_id", None)
    return doc


# ------------------------------------------------------------------ config / me
@router.get("/config", dependencies=[rate_limit("cfg", settings.rate_default)])
async def public_config():
    s = await get_settings()
    db = get_db()
    ann = await db.announcements.find({"active": True}).sort("created_at", -1).to_list(3)
    return {
        "maintenance": s["maintenance"],
        "maintenance_message": s["maintenance_message"],
        "providers": [{"id": k, "name": v, "enabled": s["providers"].get(k, True)} for k, v in PROVIDERS.items()],
        "announcements": [{"id": str(a["_id"]), "title": a["title"], "body": a["body"]} for a in ann],
        "ads": ads_core.public_view(s),
    }


class AdEventIn(BaseModel):
    event: str = Field(max_length=20)


@router.post("/ads/start", dependencies=[rate_limit("ad-start", 60)])
async def ad_start(user: dict = Depends(current_user)):
    """Create the ymid for one ad attempt. The Mini App passes it to Monetag; Monetag's server-to-server
    postback later returns it, which lets us confirm the view really happened (and who it belonged to)."""
    if not ads_core.public_view(await get_settings()):
        return {"ymid": None}
    ymid = ads_core.new_ymid()
    await get_db().ad_sessions.insert_one({"_id": ymid, "tg_id": user["tg_id"], "ts": time.time(),
                                           "created_at": datetime.now(timezone.utc)})
    return {"ymid": ymid}


class AdClaimIn(BaseModel):
    ymid: str = Field(max_length=64)


@router.post("/ads/claim", dependencies=[rate_limit("ad-claim", 60)])
async def ad_claim(b: AdClaimIn, user: dict = Depends(current_user)):
    """Turn one finished ad into `videos_per_ad` free videos. One ymid can be claimed once, only by its owner."""
    s = await get_settings()
    view = ads_core.public_view(s)
    if not view:
        return {"status": "off", "credits": user.get("credits", 0)}
    db = get_db()
    sess = await db.ad_sessions.find_one({"_id": b.ymid})
    verdict = ads_core.claim_decision(sess, user["tg_id"], ads_core.current(s)["strict"], time.time())
    if verdict != "grant":
        return {"status": verdict, "credits": user.get("credits", 0)}
    won = await db.ad_sessions.update_one({"_id": b.ymid, "tg_id": user["tg_id"], "claimed": {"$exists": False}},
                                          {"$set": {"claimed": time.time()}})
    if not won.modified_count:
        return {"status": "claimed", "credits": user.get("credits", 0)}
    doc = await db.users.find_one_and_update({"tg_id": user["tg_id"]}, {"$inc": {"credits": view["videos_per_ad"]}},
                                             return_document=True)
    return {"status": "granted", "credits": doc.get("credits", 0), "videos": view["videos_per_ad"]}


@router.post("/ads/event", dependencies=[rate_limit("ad-event", 60)])
async def ad_event(b: AdEventIn, user: dict = Depends(current_user)):
    """Counts ad outcomes per day for the admin panel (no personal data stored)."""
    if b.event not in ads_core.EVENTS:
        raise HTTPException(422, "Unknown event")
    await get_db().ad_stats.update_one({"_id": ads_core.day_key()}, {"$inc": {b.event: 1}}, upsert=True)
    return {"ok": True}


@router.get("/me", dependencies=[rate_limit("me", settings.rate_default)])
async def me(user: dict = Depends(current_user)):
    return {
        "id": user["tg_id"], "first_name": user.get("first_name", ""), "last_name": user.get("last_name", ""),
        "username": user.get("username", ""), "photo_url": user.get("photo_url", ""),
        "created_at": user.get("created_at"), "prefs": user.get("prefs", {}),
        "credits": user.get("credits", 0),
    }


class Prefs(BaseModel):
    theme: str = Field("auto", pattern="^(auto|light|dark)$")
    quality: str = Field("auto", pattern=r"^(auto|\d{3,4}p)$")
    speed: float = Field(1.0, ge=0.25, le=3)
    autoplay: bool = True


@router.put("/me/prefs", dependencies=[rate_limit("prefs", 30)])
async def set_prefs(p: Prefs, user: dict = Depends(current_user)):
    await get_db().users.update_one({"tg_id": user["tg_id"]}, {"$set": {"prefs": p.model_dump()}})
    return p


# ------------------------------------------------------------------ resolve
class ResolveIn(BaseModel):
    url: str = Field(max_length=2048)


@router.post("/resolve", dependencies=[rate_limit("resolve", settings.rate_resolve)])
async def resolve_link(body: ResolveIn, user: dict = Depends(current_user)):
    s = await get_settings()
    if s["maintenance"]:
        raise HTTPException(503, s["maintenance_message"] or "Under maintenance")
    url = body.url.strip()
    host = (urlsplit(url).hostname or "").lower()
    if any(host == b or host.endswith("." + b) for b in s["blocked_hosts"]) or video_key(url) in s["blocked_keys"]:
        raise HTTPException(451, "This content has been blocked by moderators")
    db = get_db()
    gated = ads_core.public_view(s) is not None  # ads on: each video costs one credit earned by watching an ad
    if gated and user.get("credits", 0) <= 0:
        raise HTTPException(402, {"message": "Watch an ad to unlock more videos", "code": "ad_required"})
    try:
        pb = await resolve(url, s["providers"])
    except ResolveError as e:
        await db.failures.insert_one({"tg_id": user["tg_id"], "url": url, "provider": e.provider, "stage": "resolve",
                                      "code": e.code, "error": str(e), "created_at": time.time()})
        raise HTTPException(422, {"message": str(e), "code": e.code})
    out = pb.dict()
    if gated:  # charge only after the link resolved, so a broken link never costs a credit
        left = await db.users.find_one_and_update({"tg_id": user["tg_id"], "credits": {"$gt": 0}}, {"$inc": {"credits": -1}},
                                                  return_document=True)
        if left is None:
            raise HTTPException(402, {"message": "Watch an ad to unlock more videos", "code": "ad_required"})
        out["credits"] = left.get("credits", 0)
    await db.sessions.insert_one({"tg_id": user["tg_id"], "provider": pb.provider, "created_at": time.time()})
    out["key"] = video_key(url)
    if pb.kind == "playlist":  # Mega folder: one resolve (= one credit) for every file inside it
        items = [i for i in out["items"] if video_key(i["url"]) not in s["blocked_keys"]]
        for it in items:
            it["key"] = video_key(it["url"])
        rows = await db.history.find({"tg_id": user["tg_id"], "key": {"$in": [i["key"] for i in items]}}).to_list(len(items) + 1)
        seen = {r["key"]: r for r in rows}
        for it in items:
            r = seen.get(it["key"]) or {}
            it["finished"] = bool(r.get("finished"))
            it["position"] = 0 if it["finished"] else r.get("position", 0)
            it["duration"] = r.get("duration", 0)
        out["items"] = items
        out["resume_at"] = 0
        return out
    prev = await db.history.find_one({"tg_id": user["tg_id"], "key": out["key"]})
    out["resume_at"] = prev.get("position", 0) if prev and not prev.get("finished") else 0
    return out


# ------------------------------------------------------------------ history
class ProgressIn(BaseModel):
    url: str = Field(max_length=2048)
    title: str = Field("", max_length=300)
    thumbnail: str = Field("", max_length=2048)
    provider: str = Field("", max_length=32)
    position: float = Field(0, ge=0)
    duration: float = Field(0, ge=0)


@router.post("/history/progress", dependencies=[rate_limit("progress", 90)])
async def save_progress(p: ProgressIn, user: dict = Depends(current_user)):
    finished = p.duration > 0 and p.position >= p.duration * 0.95
    now = time.time()
    await get_db().history.update_one(
        {"tg_id": user["tg_id"], "key": video_key(p.url)},
        {"$set": {"url": p.url, "title": p.title, "thumbnail": p.thumbnail, "provider": p.provider,
                  "position": 0 if finished else p.position, "duration": p.duration,
                  "finished": finished, "updated_at": now},
         "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    return {"ok": True}


@router.get("/history", dependencies=[rate_limit("hist", settings.rate_default)])
async def list_history(limit: int = 60, user: dict = Depends(current_user)):
    rows = await get_db().history.find({"tg_id": user["tg_id"]}).sort("updated_at", -1).to_list(min(limit, 200))
    return [_clean(r) for r in rows]


@router.delete("/history", dependencies=[rate_limit("hist-del", 20)])
async def clear_history(user: dict = Depends(current_user)):
    r = await get_db().history.delete_many({"tg_id": user["tg_id"]})
    return {"deleted": r.deleted_count}


@router.delete("/history/{key}", dependencies=[rate_limit("hist-del", 60)])
async def delete_history_item(key: str, user: dict = Depends(current_user)):
    await get_db().history.delete_one({"tg_id": user["tg_id"], "key": key})
    return {"ok": True}


# ------------------------------------------------------------------ saved
class SaveIn(BaseModel):
    url: str = Field(max_length=2048)
    title: str = Field("", max_length=300)
    thumbnail: str = Field("", max_length=2048)
    provider: str = Field("", max_length=32)
    duration: float = Field(0, ge=0)


@router.get("/saved", dependencies=[rate_limit("saved", settings.rate_default)])
async def list_saved(user: dict = Depends(current_user)):
    rows = await get_db().saved.find({"tg_id": user["tg_id"]}).sort("saved_at", -1).to_list(500)
    return [_clean(r) for r in rows]


@router.post("/saved", dependencies=[rate_limit("saved-w", 60)])
async def save_video(s: SaveIn, user: dict = Depends(current_user)):
    key = video_key(s.url)
    await get_db().saved.update_one(
        {"tg_id": user["tg_id"], "key": key},
        {"$set": {"url": s.url, "title": s.title, "thumbnail": s.thumbnail, "provider": s.provider,
                  "duration": s.duration, "saved_at": time.time()}},
        upsert=True,
    )
    return {"key": key}


@router.delete("/saved/{key}", dependencies=[rate_limit("saved-w", 60)])
async def remove_saved(key: str, user: dict = Depends(current_user)):
    await get_db().saved.delete_one({"tg_id": user["tg_id"], "key": key})
    return {"ok": True}


# ------------------------------------------------------------------ reports
class FailureIn(BaseModel):
    url: str = Field(max_length=2048)
    provider: str = Field("", max_length=32)
    error: str = Field("", max_length=500)


@router.post("/report/failure", dependencies=[rate_limit("fail", 30)])
async def report_failure(f: FailureIn, user: dict = Depends(current_user)):
    await get_db().failures.insert_one({"tg_id": user["tg_id"], "url": f.url, "provider": f.provider,
                                        "stage": "playback", "code": "playback", "error": f.error,
                                        "created_at": time.time()})
    return {"ok": True}


class ContentReportIn(BaseModel):
    url: str = Field(max_length=2048)
    title: str = Field("", max_length=300)
    reason: str = Field(pattern="^(illegal|adult|copyright|harmful|other)$")
    note: str = Field("", max_length=500)


@router.post("/report/content", dependencies=[rate_limit("creport", 10)])
async def report_content(r: ContentReportIn, user: dict = Depends(current_user)):
    await get_db().reports.insert_one({"tg_id": user["tg_id"], "url": r.url, "key": video_key(r.url), "title": r.title,
                                       "reason": r.reason, "note": r.note, "status": "open",
                                       "created_at": time.time()})
    return {"ok": True}
