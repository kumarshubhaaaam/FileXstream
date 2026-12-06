from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase

from .config import settings

_client: AsyncIOMotorClient | None = None


def get_db() -> AsyncIOMotorDatabase:
    global _client
    if _client is None:
        _client = AsyncIOMotorClient(settings.mongo_uri, serverSelectionTimeoutMS=5000)
    return _client[settings.mongo_db]


async def ensure_indexes() -> None:
    db = get_db()
    await db.users.create_index("tg_id", unique=True)
    await db.users.create_index("last_seen")
    await db.history.create_index([("tg_id", 1), ("key", 1)], unique=True)
    await db.history.create_index([("tg_id", 1), ("updated_at", -1)])
    await db.saved.create_index([("tg_id", 1), ("key", 1)], unique=True)
    await db.sessions.create_index("created_at")
    await db.sessions.create_index("provider")
    await db.failures.create_index("created_at")
    await db.reports.create_index("created_at")
    await db.announcements.create_index("created_at")
    # One row per ad attempt (ymid). Monetag postbacks arrive within minutes; keep 30 days for reconciliation.
    # Popular Movies & Series caches: rows nobody refreshed for 60 days expire on their own.
    await db.catalog_titles.create_index("expire_at", expireAfterSeconds=0)
    await db.catalog_seasons.create_index("expire_at", expireAfterSeconds=0)
    await db.history.create_index([("tg_id", 1), ("url", 1)])  # resume lookups of a series
    await db.ad_sessions.create_index("created_at", expireAfterSeconds=30 * 86400)
    # Rotation + the 24 h cap look up a user's granted ads per network.
    await db.ad_sessions.create_index([("tg_id", 1), ("network", 1), ("claimed", 1)])


async def ping() -> bool:
    try:
        await get_db().command("ping")
        return True
    except Exception:
        return False
