"""Server-to-server ad callbacks: Monetag postback + Tads webhook (public URLs, protected by a secret key in the query string)."""
import logging
import time

from fastapi import APIRouter, HTTPException, Request

from . import ads_core
from .db import get_db
from .settings_store import get_settings

log = logging.getLogger("filexstrem.ads")
router = APIRouter(prefix="/api/ads")


@router.get("/postback")
async def monetag_postback(request: Request):
    s = await get_settings()
    if not ads_core.key_ok(request.query_params.get("key", ""), s.get("ads_postback_key", "")):
        raise HTTPException(403, "Bad key")
    p = ads_core.parse_postback(request.query_params)
    if not p["ymid"] or not p["event_type"]:
        return {"ok": True, "ignored": True}  # 200 so Monetag does not keep retrying a test ping

    db = get_db()
    day = {"_id": ads_core.day_key()}
    sess = await db.ad_sessions.find_one({"_id": p["ymid"]})
    if sess is None:
        # Not issued by us (or older than 30 days): count it, never credit it to anyone.
        await db.ad_stats.update_one(day, {"$inc": {"pb_unmatched": 1}}, upsert=True)
        return {"ok": True, "matched": False}
    if p["telegram_id"] is not None and p["telegram_id"] != sess.get("tg_id"):
        log.warning("postback telegram_id mismatch for ymid %s", p["ymid"])
        await db.ad_stats.update_one(day, {"$inc": {"pb_mismatch": 1}}, upsert=True)
        return {"ok": True, "matched": False}

    # Idempotent: Monetag may retry. Only the first impression / click per ymid is counted.
    mark = "pb_impression" if p["event_type"] == "impression" else "pb_click"
    won = await db.ad_sessions.update_one(
        {"_id": p["ymid"], mark: {"$exists": False}},
        {"$set": {mark: time.time(), f"{mark}_reward": p["reward"], f"{mark}_price": p["price"],
                  "zone_id": p["zone_id"], "sub_zone_id": p["sub_zone_id"], "request_var": p["request_var"]}})
    if not won.modified_count:
        return {"ok": True, "duplicate": True}

    inc: dict = {"pb_revenue": p["price"]}
    if p["event_type"] == "impression":
        inc["pb_impressions"] = 1
        if p["reward"] == "valued":
            inc["pb_valued"] = 1
        elif p["reward"] == "not_valued":
            inc["pb_not_valued"] = 1
    else:
        inc["pb_clicks"] = 1
    await db.ad_stats.update_one(day, {"$inc": inc}, upsert=True)
    return {"ok": True, "matched": True}


async def _payload(request: Request) -> dict:
    """Tads may call with GET or POST (JSON body). Merge query + body; the query wins."""
    data = dict(request.query_params)
    if getattr(request, "method", "GET") == "POST":
        try:
            body = await request.json()
            if isinstance(body, dict):
                data.update({k: v for k, v in body.items() if k not in data})
        except Exception:
            pass
    return data


@router.get("/tads-postback")
@router.post("/tads-postback")
async def tads_webhook(request: Request):
    """Tads calls this when a user VIEWED a fullscreen ad of our widget: {telegram_id, widget_id}.
    There is no ymid / signature in Tads' payload, so (1) the secret key in the URL authenticates Tads, and
    (2) the view is matched to that user's newest open Tads attempt. In strict mode the app only grants free
    videos for an attempt that got matched here, so a faked onShowReward in the browser unlocks nothing."""
    s = await get_settings()
    q = await _payload(request)
    if not ads_core.key_ok(str(q.get("key", "")), s.get("tads_postback_key", "")):
        raise HTTPException(403, "Bad key")
    p = ads_core.parse_tads(q)
    if p["telegram_id"] is None:
        return {"ok": True, "ignored": True}  # test ping
    db = get_db()
    day = {"_id": ads_core.day_key()}
    cfg = ads_core.current(s)
    await db.ad_stats.update_one(day, {"$inc": {"tads_wh_views": 1}}, upsert=True)
    if cfg["tads_widget_id"] and p["widget_id"] and p["widget_id"] != cfg["tads_widget_id"]:
        await db.ad_stats.update_one(day, {"$inc": {"tads_wh_unmatched": 1}}, upsert=True)
        return {"ok": True, "matched": False}
    now = time.time()
    sess = await db.ad_sessions.find_one_and_update(
        {"tg_id": p["telegram_id"], "network": "tads", "claimed": {"$exists": False}, "pb_impression": {"$exists": False},
         "ts": {"$gte": now - ads_core.TADS_MATCH_WINDOW_S}},
        {"$set": {"pb_impression": now, "pb_impression_reward": "valued", "zone_id": p["widget_id"]}},
        sort=[("ts", -1)])
    hit = "tads_wh_matched" if sess else "tads_wh_unmatched"
    await db.ad_stats.update_one(day, {"$inc": {hit: 1}}, upsert=True)
    return {"ok": True, "matched": bool(sess)}
