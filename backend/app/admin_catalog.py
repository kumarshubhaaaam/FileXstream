"""Admin API for Popular Movies & Series: section switches, counts, featured titles, add / remove / reorder, updates."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import catalog, catalog_core as cc, catalog_sources as sources
from .ssrf import validate_url, UnsafeURL
from .config import settings
from .security import admin_required, rate_limit
from .settings_store import get_settings

router = APIRouter(prefix="/api/admin/catalog")
auth = [Depends(admin_required)]


def _kind(kind: str) -> str:
    if kind not in cc.KINDS:
        raise HTTPException(404, "Unknown kind")
    return kind


def _http(e: cc.CatalogError) -> HTTPException:
    return HTTPException(400 if e.code == "not_found" else 502, e.message)


@router.get("", dependencies=auth)
async def overview():
    s = cc.norm_settings((await get_settings(fresh=True)).get("discover"))
    out = {"img_base": settings.tmdb_image_base, "configured": catalog.configured(), "imdb_ratings": catalog.imdb_ratings_enabled(), "settings": s,
           "movie": None, "tv": None, "featured": []}
    if catalog.configured():
        for k in cc.KINDS:
            out[k] = await catalog.admin_view(k)
        for f in s["featured"]:
            if f["id"] not in s["order"][f["kind"]] or f["id"] in s["excluded"][f["kind"]]:
                continue
            it = await catalog.title_slim(f["kind"], f["id"])
            if it:
                out["featured"].append(cc.card(it))
    return out


class SettingsIn(BaseModel):
    movies_enabled: bool | None = None
    series_enabled: bool | None = None
    series_india: bool | None = None
    movies_count: int | None = Field(None, ge=1, le=cc.MAX_COUNT)
    series_count: int | None = Field(None, ge=1, le=cc.MAX_COUNT)
    india_auto_movies: bool | None = None
    auto_update: bool | None = None
    update_hours: int | None = Field(None, ge=1, le=168)
    featured_enabled: bool | None = None


@router.put("/settings", dependencies=auth)
async def update(b: SettingsIn):
    patch = b.model_dump(exclude_none=True)
    await catalog.save_discover(lambda cur: cur.update(patch))
    return {"ok": True}


class RefreshIn(BaseModel):
    kind: str = Field("all", pattern="^(all|movie|tv)$")


@router.post("/refresh", dependencies=[*auth, rate_limit("catalog-refresh", 6)])
async def refresh(b: RefreshIn):
    s = cc.norm_settings((await get_settings(fresh=True)).get("discover"))
    if b.kind not in ("movie", "all") or not s["india_auto_movies"]:
        raise HTTPException(400, "Enable India auto movies to refresh. Series remain manual.")
    try:
        return await catalog.refresh("movie")
    except cc.CatalogError as e:
        raise _http(e)


@router.get("/search", dependencies=[*auth, rate_limit("catalog-search", 30)])
async def search(kind: str, q: str = ""):
    try:
        return await catalog.search(_kind(kind), q)
    except cc.CatalogError as e:
        raise _http(e)


class TitleIn(BaseModel):
    id: int = Field(gt=0, lt=10**9)


@router.post("/{kind}/add", dependencies=[*auth, rate_limit("catalog-edit", 60)])
async def add(kind: str, b: TitleIn):
    """Add a title (any TMDB title) to the top of the list. Verified against TMDB first."""
    kind = _kind(kind)
    try:
        await catalog.detail(kind, b.id)
    except cc.CatalogError as e:
        raise _http(e)

    def edit(cur: dict):
        if b.id not in cur["order"][kind] and len(cur["order"][kind]) >= cc.MAX_CURATED:
            raise HTTPException(400, "Catalog limit reached")
        cur["order"][kind] = [b.id, *[i for i in cur["order"][kind] if i != b.id]]
        cur["excluded"][kind] = [i for i in cur["excluded"][kind] if i != b.id]

    await sources.start(kind, b.id)
    await catalog.save_discover(edit)
    return {"ok": True}


@router.delete("/{kind}/{tid}", dependencies=[*auth, rate_limit("catalog-edit", 60)])
async def remove(kind: str, tid: int):
    """Hide a title from the section (it stays out after automatic updates until restored)."""
    kind = _kind(kind)

    def edit(cur: dict):
        cur["order"][kind] = [i for i in cur["order"][kind] if i != tid]
        cur["excluded"][kind] = [tid, *[i for i in cur["excluded"][kind] if i != tid]]
        cur["featured"] = [f for f in cur["featured"] if not (f["kind"] == kind and f["id"] == tid)]

    await catalog.save_discover(edit)
    return {"ok": True}


@router.post("/{kind}/{tid}/restore", dependencies=[*auth, rate_limit("catalog-edit", 60)])
async def restore(kind: str, tid: int):
    kind = _kind(kind)
    def edit(cur: dict):
        if tid not in cur["excluded"][kind]:
            return
        cur["excluded"][kind] = [i for i in cur["excluded"][kind] if i != tid]
        if tid not in cur["order"][kind]:
            if len(cur["order"][kind]) >= cc.MAX_CURATED:
                raise HTTPException(400, "Catalog limit reached")
            cur["order"][kind].append(tid)
    await catalog.save_discover(edit)
    await sources.start(kind, tid)
    return {"ok": True}


class OrderIn(BaseModel):
    ids: list[int] = Field(max_length=cc.MAX_CURATED)


@router.put("/{kind}/order", dependencies=[*auth, rate_limit("catalog-edit", 60)])
async def reorder(kind: str, b: OrderIn):
    """Reorder selected titles only; an empty list clears the section."""
    kind = _kind(kind)
    def edit(cur: dict):
        if b.ids and (len(set(b.ids)) != len(b.ids) or set(b.ids) != set(cur["order"][kind])):
            raise HTTPException(400, "Reorder must contain the current selected titles")
        cur["order"][kind] = list(b.ids)
    await catalog.save_discover(edit)
    return {"ok": True}


@router.post("/clear", dependencies=[*auth, rate_limit("catalog-edit", 60)])
async def clear(b: RefreshIn):
    """Clear selected titles and featured entries, preserving saved playback source records."""
    kinds = cc.KINDS if b.kind == "all" else (b.kind,)
    def edit(cur: dict):
        if "movie" in kinds:
            cur["india_auto_movies"] = False
        for kind in kinds:
            cur["order"][kind] = []
            cur["excluded"][kind] = []
        cur["featured"] = [f for f in cur["featured"] if f["kind"] not in kinds]
    await catalog.save_discover(edit)
    return {"ok": True}


class FeaturedIn(BaseModel):
    items: list[dict] = Field(max_length=cc.MAX_FEATURED)


@router.put("/featured", dependencies=[*auth, rate_limit("catalog-edit", 60)])
async def featured(b: FeaturedIn):
    for f in b.items:
        if f.get("kind") not in cc.KINDS or not isinstance(f.get("id"), int):
            raise HTTPException(422, "Each featured item needs a kind (movie|tv) and a numeric id")
    await catalog.save_discover(lambda cur: cur.__setitem__("featured", b.items))
    return {"ok": True}


@router.get("/{kind}/{tid}/sources", dependencies=auth)
async def read_sources(kind: str, tid: int):
    kind = _kind(kind)
    try:
        d = await catalog.detail(kind, tid)
    except cc.CatalogError as e:
        raise _http(e)
    doc = await sources.get(kind, tid)
    return {"title": d["title"], "imdb_id": d.get("imdb_id", ""), "seasons": d.get("seasons", []),
            "manual": doc is not None, "links": (doc or {}).get("links", {}),
            "licensed_source": sources.licensed_movie(tid) if kind == "movie" else None}


@router.get("/tv/{tid}/sources/season/{number}", dependencies=auth)
async def source_episodes(tid: int, number: int):
    try:
        return await catalog.season(tid, number)
    except cc.CatalogError as e:
        raise _http(e)


class SourceIn(BaseModel):
    mode: str = Field(pattern="^(stream|embed|disabled)$")
    url: str = Field("", max_length=2048)
    season: int = Field(0, ge=0, le=999)
    episode: int = Field(0, ge=0, le=9999)


@router.put("/{kind}/{tid}/sources", dependencies=[*auth, rate_limit("catalog-edit", 60)])
async def set_source(kind: str, tid: int, b: SourceIn):
    kind = _kind(kind)
    try:
        await catalog.detail(kind, tid)
        if kind == "tv":
            sd = await catalog.season(tid, b.season)
            if not any(e["number"] == b.episode for e in sd["episodes"]):
                raise HTTPException(422, "Select an existing episode")
    except cc.CatalogError as e:
        raise _http(e)
    url = b.url.strip() if b.mode != "disabled" else ""
    if b.mode != "disabled":
        if not sources.provider_for(b.mode, url):
            raise HTTPException(422, "Use an HTTPS direct MP4/WebM/MKV/HLS/DASH URL or an approved HTTPS embed origin")
        try:
            url, _, _ = await validate_url(url)
        except (UnsafeURL, ValueError):
            raise HTTPException(422, "The media URL is invalid or not publicly reachable")
    await sources.save(kind, tid, sources.slot(kind, b.season, b.episode), b.mode, url)
    return {"ok": True}
