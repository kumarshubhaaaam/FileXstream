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
    await db.savefiles_videos.create_index("status")
    await db.integration_logs.create_index("created_dt", expireAfterSeconds=30 * 86400)
    await db.integration_logs.create_index("created_at")


async def ping() -> bool:
    try:
        await get_db().command("ping")
        return True
    except Exception:
        return False
