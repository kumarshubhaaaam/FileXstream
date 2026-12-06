"""Popular Movies & Series: Mini App API (catalog lists, title details, seasons/episodes with the user's progress).

Metadata only. Playback itself stays on the existing path: every Watch / episode button hands the link built here to
POST /api/resolve, so credits, ads, blocklists, provider switches and watch history behave exactly as for a pasted link.
A title is only marked playable when the authorized HDPlay4u source is enabled and configured for it.
"""
import re

from fastapi import APIRouter, Depends, HTTPException, Response

from . import catalog, catalog_core as cc, hdplay4u
from .api import video_key
from .config import settings
from .db import get_db
from .hdplay4u_core import HDError, parse_target
from .security import current_user, rate_limit
from .settings_store import get_settings

router = APIRouter(prefix="/api/discover")
_STATUS = {"not_found": 404, "not_configured": 503, "forbidden": 502, "rate_limited": 503}


def _http(e: cc.CatalogError) -> HTTPException:
    return HTTPException(_STATUS.get(e.code, 502), e.message)


def _kind(kind: str) -> str:
    if kind not in cc.KINDS:
        raise HTTPException(404, "Not found")
    return kind


def _episode_of(url: str) -> tuple[int, int] | None:
    try:
        t = parse_target(url)
    except HDError:
        return None
    return (t.season, t.episode) if t.is_episode else None


async def _source(s: dict) -> dict:
    """What can be played right now: provider switch + configured authorized source + blocklist."""
    avail = hdplay4u.availability()
    on = s["providers"].get("hdplay4u", True)
    return {"host": settings.hdplay4u_hosts[0] if settings.hdplay4u_hosts else "", "movie": on and avail["movie"],
            "episode": on and avail["episode"], "on": on, "blocked": set(s["blocked_keys"])}


def _why(src: dict, kind: str, imdb: str) -> str:
    if not src["on"]:
        return "Playback is currently disabled."
    if not src["movie" if kind == "movie" else "episode"]:
        return "No authorized streaming source is set up for this title type."
    if not imdb:
        return "This title has no IMDb ID, so it can't be matched to a streaming source."
    return ""


@router.get("/home", dependencies=[rate_limit("disc-home", settings.rate_default)])
async def home(response: Response, user: dict = Depends(current_user)):
    response.headers["Cache-Control"] = "private, max-age=60"
    return await catalog.home()


@router.get("/list/{kind}", dependencies=[rate_limit("disc-list", settings.rate_default)])
async def browse(kind: str, response: Response, page: int = 1, limit: int = 24, user: dict = Depends(current_user)):
    try:
        out = await catalog.browse(_kind(kind), page, limit)
    except cc.CatalogError as e:
        raise _http(e)
    response.headers["Cache-Control"] = "private, max-age=60"
    return out


@router.get("/title/{kind}/{tid}", dependencies=[rate_limit("disc-title", settings.rate_default)])
async def title(kind: str, tid: int, response: Response, user: dict = Depends(current_user)):
    response.headers["Cache-Control"] = "no-store"  # carries this user's resume point
    kind = _kind(kind)
    try:
        d = await catalog.detail(kind, tid)
    except cc.CatalogError as e:
        raise _http(e)
    s = await get_settings()
    src = await _source(s)
    imdb, db = d.get("imdb_id", ""), get_db()
    d["img_base"] = settings.tmdb_image_base
    if kind == "movie":
        url = cc.play_url(src["host"], "movie", imdb)
        why = _why(src, "movie", imdb) or ("This title has been blocked by moderators." if url and video_key(url) in src["blocked"] else "")
        row = await db.history.find_one({"tg_id": user["tg_id"], "key": video_key(url)}) if url else None
        d["play"] = {"available": not why and bool(url), "reason": why, "url": url if not why else "", "progress": cc.progress_state(row)}
        return d

    why = _why(src, "episode", imdb)
    seasons = d.get("seasons", [])
    first = next((x for x in seasons if x["number"] > 0), seasons[0] if seasons else None)
    play: dict = {"available": not why and bool(first), "reason": why or ("" if first else "No episodes are listed for this series yet."),
                  "start": None, "resume": None}
    if play["available"]:
        play["start"] = {"season": first["number"], "episode": 1, "url": cc.play_url(src["host"], "tv", imdb, first["number"], 1)}
        rows = await db.history.find({"tg_id": user["tg_id"], "url": {"$regex": f"/{re.escape(imdb)}/"}}).to_list(500)
        w = cc.latest_watched(rows, _episode_of)
        if w:
            sn, ep, row = w["season"], w["episode"], w["row"]
            target = cc.next_episode(seasons, sn, ep) if row.get("finished") else (sn, ep)
            if target:
                play["resume"] = {"season": target[0], "episode": target[1], "after_finished": bool(row.get("finished")),
                                  "url": cc.play_url(src["host"], "tv", imdb, target[0], target[1]),
                                  **cc.progress_state(None if row.get("finished") else row)}
    d["play"] = play
    return d


@router.get("/tv/{tid}/season/{number}", dependencies=[rate_limit("disc-season", settings.rate_default)])
async def season(tid: int, number: int, response: Response, user: dict = Depends(current_user)):
    try:
        d = await catalog.detail("tv", tid)
        sd = await catalog.season(tid, number)
    except cc.CatalogError as e:
        raise _http(e)
    s = await get_settings()
    src = await _source(s)
    imdb = d.get("imdb_id", "")
    usable = not _why(src, "episode", imdb)
    eps = [dict(e) for e in sd["episodes"]]
    for e in eps:
        e["url"] = cc.play_url(src["host"], "tv", imdb, number, e["number"]) if usable else ""
    keys = {video_key(e["url"]): e for e in eps if e["url"]}
    rows = await get_db().history.find({"tg_id": user["tg_id"], "key": {"$in": list(keys)}}).to_list(len(keys) + 1) if keys else []
    seen = {r["key"]: r for r in rows}
    for k, e in keys.items():
        e.update(cc.progress_state(seen.get(k)))
    for e in eps:
        if not e["url"]:
            e.update(cc.progress_state(None))
        e["playable"] = bool(e["url"]) and e["aired"] and video_key(e["url"]) not in src["blocked"]
    response.headers["Cache-Control"] = "no-store"  # carries this user's watch progress
    return {"number": number, "name": sd["name"], "episodes": eps, "available": usable, "reason": "" if usable else _why(src, "episode", imdb)}
