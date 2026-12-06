"""Admin API: Monetag ads settings + simple stats."""
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import ads_core
from .db import get_db
from .security import admin_required, rate_limit
from .settings_store import get_settings, update_settings

router = APIRouter(prefix="/api/admin/ads", dependencies=[Depends(admin_required)])


class AdsIn(BaseModel):
    enabled: bool = False
    zone_id: str = Field("", max_length=20)
    format: str = Field("interstitial", max_length=20)
    every_n: int = 1
    cooldown_s: int = 0
    timeout_s: int = 45


async def _stats(days: int = 7) -> dict:
    keys = [ads_core.day_key(time.time() - i * 86400) for i in range(days)]
    rows = await get_db().ad_stats.find({"_id": {"$in": keys}}).to_list(days)
    by_day = {r["_id"]: r for r in rows}
    return {"today": ads_core.summarize([by_day.get(keys[0], {})]),
            "week": ads_core.summarize(rows),
            "days": [{"day": k, **ads_core.summarize([by_day.get(k, {})])} for k in keys]}


@router.get("")
async def read():
    return {"config": ads_core.current(await get_settings(fresh=True)), "stats": await _stats()}


@router.put("", dependencies=[rate_limit("ads-save", 30)])
async def save(b: AdsIn):
    try:
        clean = ads_core.normalize(b.model_dump())
    except ads_core.AdsError as e:
        raise HTTPException(422, str(e))
    await update_settings({"ads": clean})
    return {"config": clean, "stats": await _stats()}
