"""Persistent operator-curated playback sources, separate from metadata caches."""
from urllib.parse import urlsplit

from .db import get_db
from .external_embed import is_allowed
from .providers import detect_provider

DIRECT = {"mp4", "webm", "mkv", "hls", "dash"}


def slot(kind, season=0, episode=0):
    return "movie" if kind == "movie" else f"s{season}e{episode}"


def provider_for(mode, url):
    """Only existing supported direct formats and explicitly permitted external embeds."""
    try:
        p = urlsplit(url)
        if p.scheme != "https" or not p.hostname or p.username or p.password or any(c in url for c in '\\\r\n\t '):
            return None
        provider = detect_provider(url)
        if mode == "stream" and provider in DIRECT:
            return provider
        if mode == "embed" and provider == "external_embed" and is_allowed(url):
            return provider
    except ValueError:
        pass
    return None


async def get(kind, tid):
    return await get_db().catalog_sources.find_one({"_id": f"{kind}:{tid}"})


async def start(kind, tid):
    # Retain existing links if a title is added again. Presence of a row means manual-only.
    await get_db().catalog_sources.update_one({"_id": f"{kind}:{tid}"}, {"$setOnInsert": {"links": {}}}, upsert=True)


async def save(kind, tid, key, mode, url):
    await get_db().catalog_sources.update_one({"_id": f"{kind}:{tid}"}, {"$set": {f"links.{key}": {"mode": mode, "url": url}}}, upsert=True)


def usable(entry, settings, video_key):
    if not isinstance(entry, dict):
        return ""
    url = entry.get("url", "")
    p = provider_for(entry.get("mode"), url)
    if not p or not settings.get("providers", {}).get(p, True):
        return ""
    host = urlsplit(url).hostname or ""
    if any(host == h or host.endswith('.' + h) for h in settings.get("blocked_hosts", [])) or video_key(url) in settings.get("blocked_keys", []):
        return ""
    return url
