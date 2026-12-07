"""Popular Movies & Series service.

Metadata comes from TMDB's official API (and, optionally, IMDb ratings from the OMDb API). Everything is cached in
MongoDB, so a user opening the app costs zero API requests:

  catalog          one doc per kind: the automatic popular list (refreshed on a schedule or by the admin)
  catalog_titles   per-title cache: card, detail and IMDb rating (detail 1-7 days, rating 7 days)
  catalog_seasons  per-season episode cache (24 h)

Only metadata is handled here. Nothing in this module finds, extracts or proxies a video stream.
"""
import asyncio
import json
import logging
import math
import time
from datetime import datetime, timedelta, timezone

from . import catalog_core as cc
from .config import settings
from .db import get_db
from .settings_store import get_settings, update_settings
from .ssrf import safe_request

log = logging.getLogger("filexstrem.catalog")

PAGE_SIZE = 20                       # TMDB list pages hold 20 titles
DETAIL_TTL = {"movie": 86400, "tv": 86400}
RELEASE_META_VERSION = 2
SEASON_TTL = 86400
RATING_TTL = 7 * 86400
KEEP_DAYS = 60                       # Mongo drops cache rows nobody refreshed for this long (TTL index on expire_at)
_HOME_TTL = 60.0

_home_cache: dict[str, tuple[float, dict]] = {}
_refresh_lock = asyncio.Lock()
_load_lock = asyncio.Lock()
_enrich_task: asyncio.Task | None = None


def configured() -> bool:
    return bool(settings.tmdb_api_key or settings.tmdb_access_token)


def imdb_ratings_enabled() -> bool:
    return bool(settings.omdb_api_key)


def _expire() -> datetime:
    return datetime.now(timezone.utc) + timedelta(days=KEEP_DAYS)


def invalidate() -> None:
    _home_cache.clear()


# ------------------------------------------------------------------ HTTP (TMDB / OMDb)
async def _get_json(url: str, params: dict | None = None, headers: dict | None = None, retries: int = 2) -> dict:
    from urllib.parse import urlencode

    full = url + (("?" + urlencode(params)) if params else "")
    for attempt in range(retries + 1):
        try:
            resp, body, _ = await safe_request("GET", full, headers={"Accept": "application/json", **(headers or {})},
                                               timeout=10, read_limit=2 * 1024 * 1024)
        except Exception as e:  # class name only: the message may contain the URL (and with it the API key)
            if attempt < retries:
                await asyncio.sleep(0.4 * (attempt + 1))
                continue
            raise cc.CatalogError(f"The metadata service could not be reached ({type(e).__name__})", "unreachable")
        st = resp.status_code
        if st == 429 or st >= 500:
            if attempt < retries:
                await asyncio.sleep(min(2.0, 0.6 * (attempt + 1)))
                continue
            raise cc.CatalogError("The metadata service is busy, try again shortly", "rate_limited" if st == 429 else "unreachable")
        if st in (401, 403):
            raise cc.CatalogError("The metadata API key was rejected", "forbidden")
        if st == 404:
            raise cc.CatalogError("Not found", "not_found")
        if st >= 400:
            raise cc.CatalogError(f"The metadata service returned an error (HTTP {st})", "unreachable")
        try:
            data = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise cc.CatalogError("The metadata service returned an unexpected response", "malformed")
        if not isinstance(data, dict):
            raise cc.CatalogError("The metadata service returned an unexpected response", "malformed")
        return data
    raise cc.CatalogError("The metadata service could not be reached", "unreachable")  # pragma: no cover


async def tmdb(path: str, **params) -> dict:
    if not configured():
        raise cc.CatalogError("Movies and series are not set up yet (no TMDB API key)", "not_configured")
    headers, q = {}, {"language": settings.tmdb_language, **{k: v for k, v in params.items() if v is not None}}
    if settings.tmdb_access_token:
        headers["Authorization"] = f"Bearer {settings.tmdb_access_token}"
    else:
        q["api_key"] = settings.tmdb_api_key
    return await _get_json(settings.tmdb_api_base + path, q, headers)


async def omdb_rating(imdb_id: str) -> tuple[float | None, int]:
    """IMDb rating + vote count for one IMDb ID. (None, 0) on any problem: ratings are a bonus, never a failure."""
    if not imdb_ratings_enabled() or not cc.IMDB_ID.match(imdb_id or ""):
        return None, 0
    try:
        raw = await _get_json(settings.omdb_api_base + "/", {"i": imdb_id, "apikey": settings.omdb_api_key}, retries=1)
    except cc.CatalogError:
        return None, 0
    return cc.parse_omdb(raw)


# ------------------------------------------------------------------ per-title cache
def _fresh(doc: dict | None, field: str, ttl: float) -> bool:
    return bool(doc and doc.get(field) and time.time() - float(doc[field]) < ttl)


async def _title_doc(kind: str, tid: int) -> dict | None:
    return await get_db().catalog_titles.find_one({"_id": f"{kind}:{tid}"})


async def _imdb_for(kind: str, tid: int, doc: dict | None = None) -> str:
    """IMDb ID of a title (from cache, else one TMDB call)."""
    doc = doc if doc is not None else await _title_doc(kind, tid)
    if doc and doc.get("imdb_id"):
        return doc["imdb_id"]
    d = await detail(kind, tid)
    return d.get("imdb_id", "")


async def detail(kind: str, tid: int) -> dict:
    """Detail payload for one title, cached. Adds the IMDb rating when OMDb is configured."""
    if kind not in cc.KINDS or tid <= 0:
        raise cc.CatalogError("Not found", "not_found")
    db = get_db()
    doc = await _title_doc(kind, tid)
    if _fresh(doc, "detail_at", DETAIL_TTL[kind]) and doc.get("detail") and "cast" in doc["detail"] and (kind != "movie" or (doc.get("release_meta_version") == RELEASE_META_VERSION and "date" in doc["detail"])):
        d = dict(doc["detail"])
    else:
        raw = await tmdb(f"/{kind}/{tid}", append_to_response="external_ids,credits" if kind == "tv" else "credits,release_dates")
        d = cc.detail(kind, raw)
        if not d or d["id"] != tid:
            raise cc.CatalogError("Not found", "not_found")
        keep = {"detail": d, "detail_at": time.time(), "slim": cc.slim(kind, raw, partial=kind == "movie") or (doc or {}).get("slim"), "imdb_id": d["imdb_id"],
                "release_meta_version": RELEASE_META_VERSION, "release_retry_at": 0, "release_not_found": False,
                "expire_at": _expire()}
        await db.catalog_titles.update_one({"_id": f"{kind}:{tid}"}, {"$set": keep}, upsert=True)
        doc = {**(doc or {}), **keep}
    d = await _apply_imdb(kind, tid, d, doc)
    return d


async def _apply_imdb(kind: str, tid: int, d: dict, doc: dict | None) -> dict:
    """Swap in the real IMDb rating (cached 7 days) when OMDb is configured and the title has an IMDb ID."""
    if not d.get("imdb_id") or not imdb_ratings_enabled():
        d["imdb_rating"], d["imdb_votes"] = None, 0
        return d
    if _fresh(doc, "rating_at", RATING_TTL):
        r, v = doc.get("imdb_rating"), doc.get("imdb_votes", 0)
    else:
        r, v = await omdb_rating(d["imdb_id"])
        await get_db().catalog_titles.update_one({"_id": f"{kind}:{tid}"},
                                                 {"$set": {"imdb_rating": r, "imdb_votes": v, "rating_at": time.time(), "expire_at": _expire()}},
                                                 upsert=True)
    d["imdb_rating"], d["imdb_votes"] = r, v
    if r is not None:
        d["rating"], d["rating_src"] = r, "imdb"
    return d


async def title_slim(kind: str, tid: int) -> dict | None:
    """Stored card of a title (used for admin-added titles); fetches it once if unknown. None if it cannot be shown."""
    doc = await _title_doc(kind, tid)
    if doc and doc.get("slim"):
        slim = dict(doc["slim"])
        old_detail = doc.get("detail") or {}
        if imdb_ratings_enabled() and doc.get("imdb_rating") is not None:
            slim = cc.with_rating(slim, doc["imdb_rating"])
        if kind != "movie":
            return slim
        if "date" not in slim and "date" in old_detail:
            slim.update(date=old_detail.get("date", ""), status=old_detail.get("status", ""))
        if "date" in slim and doc.get("release_meta_version") == RELEASE_META_VERSION and _fresh(doc, "detail_at", DETAIL_TTL[kind]):
            return slim
        # Refresh every selected movie daily, even if the old data marked it released.
        if _fresh(doc, "release_retry_at", 3600):
            return None if doc.get("release_not_found") else slim
        try:
            d = await detail(kind, tid)
            fresh = await _title_doc(kind, tid)
            return {**((fresh or {}).get("slim") or slim), "rating": d.get("rating"), "rating_src": d.get("rating_src", "")}
        except cc.CatalogError as e:
            await get_db().catalog_titles.update_one({"_id": f"{kind}:{tid}"}, {"$set": {"release_retry_at": time.time(), "release_not_found": e.code == "not_found"}})
            return None if e.code == "not_found" else slim
    try:
        await detail(kind, tid)
    except cc.CatalogError:
        return None
    doc = await _title_doc(kind, tid)
    return (doc or {}).get("slim")


async def season(tid: int, number: int) -> dict:
    if tid <= 0 or not 0 <= number <= 999:
        raise cc.CatalogError("Not found", "not_found")
    db, key = get_db(), f"{tid}:{number}"
    doc = await db.catalog_seasons.find_one({"_id": key})
    if _fresh(doc, "fetched_at", SEASON_TTL) and isinstance(doc.get("episodes"), list):
        return {"name": doc.get("name", ""), "episodes": doc["episodes"]}
    raw = await tmdb(f"/tv/{tid}/season/{number}")
    eps = cc.episodes(raw)
    name = cc._text(raw.get("name"), 80) or (f"Season {number}" if number else "Specials")
    await db.catalog_seasons.update_one({"_id": key}, {"$set": {"name": name, "episodes": eps, "fetched_at": time.time(), "expire_at": _expire()}}, upsert=True)
    return {"name": name, "episodes": eps}


# ------------------------------------------------------------------ the automatic popular list
async def _fetch_popular(kind: str, india: bool = False) -> list[dict]:
    """Global popular list; for series optionally mixed with TMDB's popular Indian series (origin country IN)."""
    pages = math.ceil(cc.MAX_COUNT / PAGE_SIZE) + 1  # one spare page: titles without a poster are skipped

    def shape(results) -> list[dict]:
        out, seen = [], set()
        for page in results:
            for raw in (page.get("results") or []) if isinstance(page, dict) else []:
                it = cc.slim(kind, raw)
                if it and it["id"] not in seen:
                    seen.add(it["id"])
                    out.append(it)
        return out

    results = await asyncio.gather(*(tmdb(f"/{kind}/popular", page=p) for p in range(1, pages + 1)), return_exceptions=True)
    ok = [r for r in results if isinstance(r, dict)]
    if not ok:
        err = next((r for r in results if isinstance(r, cc.CatalogError)), None)
        raise err or cc.CatalogError("The metadata service returned nothing", "unreachable")
    items = shape(ok)
    if india and kind == "tv":
        ind = await asyncio.gather(*(tmdb("/discover/tv", with_origin_country="IN", sort_by="popularity.desc", include_adult="false", page=p) for p in range(1, 5)), return_exceptions=True)
        items = cc.interleave(items, shape([r for r in ind if isinstance(r, dict)]))  # an Indian-list failure just leaves the global list
    return items[:cc.MAX_COUNT]


async def _fetch_india_movies() -> list[dict]:
    """India-available recent movies ranked by TMDB popularity, not measured India-only viewing trends."""
    today = datetime.now(timezone.utc).date()
    query = dict(watch_region="IN", with_watch_monetization_types="flatrate|free|ads|rent|buy",
                 sort_by="popularity.desc", include_adult="false", include_video="false",
                 **{"primary_release_date.gte": (today - timedelta(days=180)).isoformat(),
                    "primary_release_date.lte": today.isoformat()})
    pages = await asyncio.gather(*(tmdb("/discover/movie", page=p, **query) for p in range(1, 7)))
    out, seen = [], set()
    for page in pages:
        for raw in page.get("results") or []:
            if not isinstance(raw, dict) or raw.get("adult"):
                continue
            it = cc.slim("movie", raw)
            if it and it["id"] not in seen:
                seen.add(it["id"])
                out.append(it)
    return out[:cc.MAX_COUNT]


async def refresh(kind: str, enrich: bool = True) -> dict:
    """Re-read the popular list of one kind from TMDB and store it. Keeps the old list if TMDB fails."""
    async with _refresh_lock:
        db = get_db()
        s = cc.json_catalog_settings((await get_settings()).get("discover"))
        india_movies = kind == "movie" and s["india_auto_movies"]
        try:
            items = await _fetch_india_movies() if india_movies else await _fetch_popular(kind, s["series_india"])
        except cc.CatalogError as e:
            await db.catalog.update_one({"_id": kind}, {"$set": {"error": e.message, "error_at": time.time()}}, upsert=True)
            invalidate()
            raise
        await db.catalog.update_one({"_id": kind}, {"$set": {"items": items, "updated_at": time.time(), "error": "", "india_movies": india_movies}}, upsert=True)
        invalidate()
        log.info("catalog %s refreshed: %d titles", kind, len(items))
    if enrich and imdb_ratings_enabled():
        _spawn_enrich(kind)
    return {"kind": kind, "count": len(items)}


def _spawn_enrich(kind: str) -> None:
    global _enrich_task
    if _enrich_task and not _enrich_task.done():
        return
    _enrich_task = asyncio.create_task(_enrich_safely(kind))


async def _enrich_safely(kind: str) -> None:
    try:
        await enrich(kind)
    except Exception:
        log.exception("catalog enrich failed")


async def enrich(kind: str) -> int:
    """Attach real IMDb ratings to the titles users actually see (top `count`), at most once per title per week.
    Uses the cached title doc first, so a daily refresh costs OMDb requests only for new entrants."""
    db = get_db()
    s = cc.json_catalog_settings((await get_settings()).get("discover"))
    doc = await db.catalog.find_one({"_id": kind})
    items = list((doc or {}).get("items") or [])[:cc.kind_count(s, kind)]
    sem, changed = asyncio.Semaphore(6), 0

    async def one(it: dict) -> None:
        nonlocal changed
        async with sem:
            tdoc = await _title_doc(kind, it["id"])
            if _fresh(tdoc, "rating_at", RATING_TTL):
                r = tdoc.get("imdb_rating")
            else:
                try:
                    imdb = await _imdb_for(kind, it["id"], tdoc)
                except cc.CatalogError:
                    return
                r, v = await omdb_rating(imdb)
                await db.catalog_titles.update_one({"_id": f"{kind}:{it['id']}"},
                                                   {"$set": {"imdb_rating": r, "imdb_votes": v, "rating_at": time.time(), "expire_at": _expire()}},
                                                   upsert=True)
            if r is not None and (it.get("rating"), it.get("rating_src")) != (r, "imdb"):
                it["rating"], it["rating_src"] = r, "imdb"
                changed += 1

    await asyncio.gather(*(one(it) for it in items))
    if changed:
        stored = list((doc or {}).get("items") or [])
        by = {i["id"]: i for i in items}
        await db.catalog.update_one({"_id": kind}, {"$set": {"items": [by.get(i["id"], i) for i in stored]}})
        invalidate()
    return changed


async def touch_curated(s: dict) -> None:
    """Keep admin-chosen titles (order + featured) out of the cache's TTL cleanup."""
    ids = [f"{k}:{i}" for k in cc.KINDS for i in s["order"][k]] + [f"{f['kind']}:{f['id']}" for f in s["featured"]]
    if ids:
        await get_db().catalog_titles.update_many({"_id": {"$in": ids}}, {"$set": {"expire_at": _expire()}})


# ------------------------------------------------------------------ what users see
async def _effective(kind: str, s: dict) -> tuple[list[dict], float]:
    doc = await get_db().catalog.find_one({"_id": kind})
    auto = list((doc or {}).get("items") or [])
    if kind == "movie" and s["india_auto_movies"] and not (doc or {}).get("india_movies"):
        auto = []
    by = {i["id"]: i for i in auto}
    sem = asyncio.Semaphore(5)
    async def one(tid):
        async with sem:
            return (await title_slim(kind, tid)) if kind == "movie" else (by.get(tid) or await title_slim(kind, tid))
    pinned = [i for i in await asyncio.gather(*(one(tid) for tid in s["order"][kind])) if i]
    return cc.merge_list(kind, auto, pinned, s), float((doc or {}).get("updated_at") or 0)


async def _ensure_loaded(kind: str) -> None:
    """First ever request: nothing stored yet. Load the list once (without waiting for IMDb ratings)."""
    if not configured():
        return
    doc = await get_db().catalog.find_one({"_id": kind})
    if doc and doc.get("items"):
        return
    async with _load_lock:  # concurrent first visitors share one load
        doc = await get_db().catalog.find_one({"_id": kind})
        if doc and doc.get("items"):
            return
        # a recent failed load is not retried on every request (the scheduler retries hourly)
        if doc and doc.get("error") and time.time() - float(doc.get("error_at") or 0) < 60:
            return
        try:
            await refresh(kind, enrich=True)
        except cc.CatalogError:
            pass


async def home() -> dict:
    """Everything the homepage needs in one cached payload."""
    s = cc.json_catalog_settings((await get_settings()).get("discover"))
    hit = _home_cache.get("home")
    if hit and time.monotonic() - hit[0] < _HOME_TTL:
        return hit[1]
    out: dict = {"configured": configured(), "imdb": imdb_ratings_enabled(), "movies": None, "series": None, "upcoming": None, "featured": [], "error": ""}
    if configured():
        for kind, key in (("movie", "movies"), ("tv", "series")):
            if not cc.kind_enabled(s, kind):
                continue
            items, updated = await _effective(kind, s)
            if kind == "movie":
                upcoming = [i for i in items if cc.not_released(i)]
                upcoming.sort(key=lambda i: i.get("date") or "9999-12-31")
                items = [i for i in items if not cc.not_released(i)]
                out["upcoming"] = {"items": [cc.card(i) for i in upcoming], "total": len(upcoming), "updated_at": updated}
            out[key] = {"items": [cc.card(i) for i in items], "total": len(items), "updated_at": updated}
        if s["featured_enabled"]:
            for f in s["featured"]:
                if not cc.kind_enabled(s, f["kind"]) or f["id"] not in s["order"][f["kind"]] or f["id"] in s["excluded"][f["kind"]]:
                    continue
                it = await title_slim(f["kind"], f["id"])
                if it and not cc.not_released(it):
                    out["featured"].append(cc.featured_card(it))
    _home_cache["home"] = (time.monotonic(), out)
    return out


async def browse(kind: str, page: int, limit: int) -> dict:
    s = cc.json_catalog_settings((await get_settings()).get("discover"))
    upcoming = kind == "upcoming"
    if upcoming:
        kind = "movie"
    if kind not in cc.KINDS or not cc.kind_enabled(s, kind) or not configured():
        raise cc.CatalogError("Not found", "not_found")
    items, _ = await _effective(kind, s)
    if kind == "movie":
        items = [i for i in items if cc.not_released(i) == upcoming]
        if upcoming:
            items.sort(key=lambda i: i.get("date") or "9999-12-31")
    res = cc.paginate([cc.card(i) for i in items], page, limit)
    return res


# ------------------------------------------------------------------ admin helpers
async def search(kind: str, q: str) -> list[dict]:
    q = q.strip()
    if kind not in cc.KINDS or len(q) < 2:
        return []
    if cc.IMDB_ID.fullmatch(q.lower()):
        raw = await tmdb(f"/find/{q.lower()}", external_source="imdb_id")
        results = raw.get("movie_results" if kind == "movie" else "tv_results") or []
    else:
        raw = await tmdb(f"/search/{kind}", query=q[:100], include_adult="false", page=1)
        results = raw.get("results") or []
    out = [cc.slim(kind, r) for r in results[:12] if isinstance(r, dict) and not r.get("adult")]
    return [cc.card(x) for x in out if x]


async def admin_view(kind: str) -> dict:
    """The list as the admin edits it: effective order, plus removed titles so they can be restored."""
    s = cc.json_catalog_settings((await get_settings(fresh=True)).get("discover"))
    items, updated = await _effective(kind, s)
    doc = await get_db().catalog.find_one({"_id": kind}) or {}
    removed = []
    byid = {i["id"]: i for i in doc.get("items") or []}
    for tid in s["excluded"][kind]:
        it = byid.get(tid) or await title_slim(kind, tid)
        if it:
            removed.append(cc.card(it))
    return {"items": [cc.card(i) for i in items], "removed": removed, "updated_at": updated, "error": doc.get("error", "") if kind == "movie" and s["india_auto_movies"] else "",
            "auto_total": len(doc.get("items") or []) if kind == "movie" and s["india_auto_movies"] and doc.get("india_movies") else 0}


async def save_discover(mutator) -> dict:
    """Read-modify-write of settings.discover. `mutator(dict)` edits a normalised copy; the result is re-normalised."""
    cur = cc.json_catalog_settings((await get_settings(fresh=True)).get("discover"))
    mutator(cur)
    new = cc.json_catalog_settings(cur)
    new["featured"] = [f for f in new["featured"] if f["id"] in new["order"][f["kind"]] and f["id"] not in new["excluded"][f["kind"]]]
    await update_settings({"discover": new})
    invalidate()
    await touch_curated(new)
    return new


# ------------------------------------------------------------------ scheduler
async def _due(kind: str, s: dict) -> bool:
    if not cc.kind_enabled(s, kind):
        return False
    doc = await get_db().catalog.find_one({"_id": kind})
    if kind == "movie" and s["india_auto_movies"] and not (doc or {}).get("india_movies"):
        return time.time() - float((doc or {}).get("error_at") or 0) >= 3600
    last = float((doc or {}).get("updated_at") or 0)
    # failed refreshes are retried hourly instead of waiting a full interval
    wait = min(s["update_hours"] * 3600, 3600) if (doc or {}).get("error") else s["update_hours"] * 3600
    return time.time() - last >= wait


async def scheduler(poll: float = 600.0) -> None:
    """Background loop: refresh each enabled kind when its automatic update is due. Runs in the one app process."""
    await asyncio.sleep(5)
    while True:
        try:
            if configured():
                s = cc.json_catalog_settings((await get_settings(fresh=True)).get("discover"))
                if s["movies_enabled"] and s["order"]["movie"]:
                    await _effective("movie", s)
                    invalidate()
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("catalog scheduler error")
        await asyncio.sleep(poll)
