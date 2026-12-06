"""Admin API: Monetag + Tads ads settings, postback / webhook URLs and simple stats."""
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import ads_core
from .config import settings
from .db import get_db
from .security import admin_required, rate_limit
from .settings_store import get_settings, update_settings

router = APIRouter(prefix="/api/admin/ads", dependencies=[Depends(admin_required)])


class AdsIn(BaseModel):
    enabled: bool = False
    zone_id: str = Field("", max_length=20)
    format: str = Field("interstitial", max_length=20)
    videos_per_ad: int = 3
    strict: bool = False
    timeout_s: int = 45
    monetag_enabled: bool = True
    tads_enabled: bool = False
    tads_widget_id: str = Field("", max_length=20)
    tads_strict: bool = False
    tads_debug: bool = False


async def _stats(days: int = 7) -> dict:
    keys = [ads_core.day_key(time.time() - i * 86400) for i in range(days)]
    rows = await get_db().ad_stats.find({"_id": {"$in": keys}}).to_list(days)
    by_day = {r["_id"]: r for r in rows}
    return {"today": ads_core.summarize([by_day.get(keys[0], {})]),
            "week": ads_core.summarize(rows),
            "days": [{"day": k, **ads_core.summarize([by_day.get(k, {})])} for k in keys]}


async def _key_info(field: str, build, rotate: bool = False) -> dict:
    s = await get_settings(fresh=True)
    key = s.get(field, "")
    if rotate or not key:
        key = ads_core.make_key()
        await update_settings({field: key})
    base = settings.public_url
    return {"url": build(base, key) if base else "", "needs_public_url": not base}


async def _postback_info(rotate: bool = False) -> dict:
    return await _key_info("ads_postback_key", ads_core.postback_url, rotate)


async def _tads_info(rotate: bool = False) -> dict:
    return await _key_info("tads_postback_key", ads_core.tads_postback_url, rotate)


async def _bundle() -> dict:
    return {"stats": await _stats(), "postback": await _postback_info(), "tads_postback": await _tads_info(),
            "cap": ads_core.NETWORK_DAILY_CAP}


@router.get("")
async def read():
    return {"config": ads_core.current(await get_settings(fresh=True)), **await _bundle()}


@router.post("/postback-key", dependencies=[rate_limit("ads-key", 10)])
async def rotate_postback_key():
    """New secret. The old postback URL stops working, so paste the new one into Monetag right after."""
    return await _postback_info(rotate=True)


@router.post("/tads-key", dependencies=[rate_limit("ads-key", 10)])
async def rotate_tads_key():
    """New secret for the Tads webhook URL. Paste the new URL into your Tads widget right after."""
    return await _tads_info(rotate=True)


@router.put("", dependencies=[rate_limit("ads-save", 30)])
async def save(b: AdsIn):
    try:
        clean = ads_core.normalize(b.model_dump())
    except ads_core.AdsError as e:
        raise HTTPException(422, str(e))
    await update_settings({"ads": clean})
    return {"config": clean, **await _bundle()}
