"""Monetag server-to-server postback receiver (public URL, protected by a secret key in the query string)."""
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
