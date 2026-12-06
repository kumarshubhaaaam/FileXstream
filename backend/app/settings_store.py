"""Runtime settings (maintenance, provider toggles, blocklists) stored in MongoDB, cached briefly."""
import time

from .db import get_db
from .providers import PROVIDERS

_cache: tuple[float, dict] | None = None


def _defaults() -> dict:
    return {"maintenance": False, "maintenance_message": "We'll be right back.",
            "providers": {k: True for k in PROVIDERS}, "blocked_hosts": [], "blocked_keys": [], "ads": {}}


async def get_settings(fresh: bool = False) -> dict:
    global _cache
    if not fresh and _cache and time.monotonic() - _cache[0] < 5:
        return _cache[1]
    doc = await get_db().settings.find_one({"_id": "global"}) or {}
    s = _defaults()
    s.update({k: v for k, v in doc.items() if k != "_id"})
    s["providers"] = {**_defaults()["providers"], **s.get("providers", {})}
    _cache = (time.monotonic(), s)
    return s


async def update_settings(patch: dict) -> dict:
    global _cache
    await get_db().settings.update_one({"_id": "global"}, {"$set": patch}, upsert=True)
    _cache = None
    return await get_settings(fresh=True)
