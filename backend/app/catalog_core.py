"""Popular Movies & Series: pure helpers (shaping TMDB/OMDb data, admin curation, playback links, pagination).

No network, no database and no settings access, so everything here is unit-testable. Metadata only: nothing in this
module extracts or guesses a stream. Playback links are built from an IMDb ID plus the host of the authorized
streaming source that the administrator configured (see hdplay4u.py).
"""
import re
from datetime import date, datetime, timedelta, timezone

KINDS = ("movie", "tv")
KIND_LABEL = {"movie": "Movie", "tv": "Series"}
MAX_COUNT = 100          # most titles the catalog keeps per kind (admin can show up to this many)
DEFAULT_COUNT = 50
MAX_FEATURED = 6
MAX_CURATED = 200        # cap on admin-curated ids per kind (order / excluded)

IMDB_ID = re.compile(r"^tt\d{7,10}$")
_IMG = re.compile(r"^/[A-Za-z0-9_\-]{5,64}\.(?:jpg|jpeg|png|webp)$")
_YEAR = re.compile(r"^(\d{4})")


class CatalogError(Exception):
    def __init__(self, message: str, code: str = "error"):
        super().__init__(message)
        self.message, self.code = message, code


# ------------------------------------------------------------------ small parsers
def img_path(p) -> str:
    """TMDB image path ("/abc123.jpg") or "". Anything else is dropped, so a path can never carry a URL."""
    return p if isinstance(p, str) and _IMG.match(p) else ""


def year_of(d) -> int:
    m = _YEAR.match(d) if isinstance(d, str) else None
    return int(m.group(1)) if m else 0


def _num(v, default=0.0) -> float:
    try:
        f = float(v)
        return f if f == f and f not in (float("inf"), float("-inf")) else default
    except (TypeError, ValueError):
        return default


def _int(v, default=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _text(v, limit: int) -> str:
    return v.strip()[:limit] if isinstance(v, str) else ""


def parse_omdb(raw) -> tuple[float | None, int]:
    """OMDb response -> (imdbRating, imdbVotes). "N/A", errors and out-of-range values give (None, 0)."""
    if not isinstance(raw, dict) or str(raw.get("Response", "True")).lower() == "false":
        return None, 0
    r = _num(raw.get("imdbRating"), -1)
    votes = _int(str(raw.get("imdbVotes", "0")).replace(",", ""), 0)
    return (round(r, 1), votes) if 0 < r <= 10 else (None, 0)


def pick_rating(tmdb_vote, tmdb_votes, imdb) -> tuple[float | None, str]:
    """Real IMDb rating when known, else the TMDB score (labelled as such), else nothing. Never relabels one as the other."""
    if imdb is not None and 0 < imdb <= 10:
        return round(float(imdb), 1), "imdb"
    v = _num(tmdb_vote)
    if v > 0 and _int(tmdb_votes) >= 1:
        return round(v, 1), "tmdb"
    return None, ""


def _release_day(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def india_today():
    return datetime.now(timezone(timedelta(hours=5, minutes=30))).date()


def movie_release_date(raw: dict) -> str:
    """Prefer Indian public release dates, not festival premieres. Fall back to TMDB's general date."""
    dates = raw.get("release_dates") or {}
    candidates = []
    for region in dates.get("results", []) if isinstance(dates, dict) else []:
        if not isinstance(region, dict) or region.get("iso_3166_1") != "IN":
            continue
        for row in region.get("release_dates") or []:
            if not isinstance(row, dict) or row.get("type") not in (2, 3, 4, 5, 6):
                continue
            value = _text(row.get("release_date"), 10)
            if _release_day(value):
                candidates.append(value)
    fallback = _text(raw.get("release_date"), 10)
    return min(candidates) if candidates else (fallback if _release_day(fallback) else "")


def movie_upcoming(item: dict, today: date | None = None) -> bool:
    if item.get("kind") != "movie":
        return False
    today = today or india_today()
    released_on = _release_day(item.get("date") or item.get("release_date") or "")
    status = str(item.get("status") or "").strip().lower()
    return bool((released_on and released_on > today) or status in {"rumored", "planned", "in production", "post production"})


def movie_release_pending(item: dict) -> bool:
    return (item.get("kind") == "movie" and not movie_upcoming(item)
            and not _release_day(item.get("date") or item.get("release_date") or "")
            and str(item.get("status") or "").strip().lower() != "released")


def not_released(item: dict) -> bool:
    return movie_upcoming(item) or movie_release_pending(item)


# ------------------------------------------------------------------ TMDB -> our shapes
def slim(kind: str, raw: dict, imdb_rating: float | None = None, *, partial: bool = False) -> dict | None:
    """One TMDB list/detail entry -> the small card we store. None when it has no id, title or poster (not showable)."""
    if kind not in KINDS or not isinstance(raw, dict) or raw.get("adult"):
        return None
    tid = _int(raw.get("id"))
    title = _text(raw.get("title") if kind == "movie" else raw.get("name"), 200)
    poster = img_path(raw.get("poster_path"))
    if tid <= 0 or (not partial and (not title or not poster)):
        return None
    if not title:
        title = _text(raw.get("original_title") if kind == "movie" else raw.get("original_name"), 200) or f"{KIND_LABEL[kind]} #{tid}"
    release = movie_release_date(raw) if kind == "movie" else _text(raw.get("first_air_date"), 10)
    rating, src = pick_rating(raw.get("vote_average"), raw.get("vote_count"), imdb_rating)
    return {
        "id": tid, "kind": kind, "title": title,
        "year": year_of(release),
        "date": release,
        "status": _text(raw.get("status"), 40),
        "poster": poster, "backdrop": img_path(raw.get("backdrop_path")),
        "overview": _text(raw.get("overview"), 240),
        "rating": rating, "rating_src": src,
    }


def with_rating(item: dict, imdb_rating: float | None, tmdb_vote=None, tmdb_votes=None) -> dict:
    """Copy of a stored card with its rating recomputed (used once an IMDb rating is known)."""
    out = dict(item)
    if imdb_rating is not None:
        out["rating"], out["rating_src"] = pick_rating(None, None, imdb_rating)
    elif tmdb_vote is not None:
        out["rating"], out["rating_src"] = pick_rating(tmdb_vote, tmdb_votes, None)
    return out


def card(item: dict) -> dict:
    """What a rail / grid card needs (and nothing else), keeping list payloads small."""
    return {**{k: item.get(k) for k in ("id", "kind", "title", "year", "poster", "rating", "rating_src")},
            "date": item.get("date", ""), "upcoming": movie_upcoming(item),
            **({"release_pending": True} if movie_release_pending(item) else {})}


def featured_card(item: dict) -> dict:
    return {**card(item), "backdrop": item.get("backdrop", ""), "overview": item.get("overview", "")}


def cast_credits(credits) -> list[dict]:
    rows = credits.get("cast") if isinstance(credits, dict) else []
    out, seen = [], set()
    for person in rows if isinstance(rows, list) else []:
        if not isinstance(person, dict):
            continue
        pid, name = _int(person.get("id")), _text(person.get("name"), 160)
        if pid <= 0 or not name or pid in seen:
            continue
        seen.add(pid)
        out.append({"id": pid, "name": name, "character": _text(person.get("character"), 160),
                    "profile": img_path(person.get("profile_path"))})
        if len(out) >= 15:
            break
    return out


def detail(kind: str, raw: dict) -> dict | None:
    """TMDB detail (with external_ids appended for series) -> the detail page payload."""
    base = slim(kind, raw, partial=kind == "movie")
    if not base or not isinstance(raw, dict):
        return None
    ext = raw.get("external_ids") if isinstance(raw.get("external_ids"), dict) else {}
    imdb = raw.get("imdb_id") or ext.get("imdb_id") or ""
    imdb = imdb if isinstance(imdb, str) and IMDB_ID.match(imdb) else ""
    genres = [_text(g.get("name"), 40) for g in raw.get("genres") or [] if isinstance(g, dict) and g.get("name")][:5]
    if kind == "movie":
        runtime = _int(raw.get("runtime"))
        date_ = base["date"]
    else:
        rt = [x for x in raw.get("episode_run_time") or [] if _int(x) > 0]
        runtime = _int(rt[0]) if rt else 0
        date_ = _text(raw.get("first_air_date"), 10)
    out = {
        **{k: base[k] for k in ("id", "kind", "title", "year", "poster", "backdrop", "rating", "rating_src")},
        "overview": _text(raw.get("overview"), 2000), "tagline": _text(raw.get("tagline"), 200),
        "genres": genres, "cast": cast_credits(raw.get("credits")), "runtime": runtime, "date": date_, "status": _text(raw.get("status"), 40),
        "imdb_id": imdb, "tmdb_rating": round(_num(raw.get("vote_average")), 1), "tmdb_votes": _int(raw.get("vote_count")),
    }
    if kind == "tv":
        seasons = []
        for s in raw.get("seasons") or []:
            n, eps = _int(s.get("season_number"), -1) if isinstance(s, dict) else -1, _int(s.get("episode_count")) if isinstance(s, dict) else 0
            if n < 0 or eps <= 0:
                continue
            seasons.append({"number": n, "name": _text(s.get("name"), 80) or (f"Season {n}" if n else "Specials"),
                            "episodes": eps, "year": year_of(s.get("air_date")), "poster": img_path(s.get("poster_path"))})
        seasons.sort(key=lambda x: (x["number"] == 0, x["number"]))  # specials last
        out["seasons"] = seasons
        out["season_count"] = _int(raw.get("number_of_seasons")) or len([s for s in seasons if s["number"] > 0])
        out["episode_count"] = _int(raw.get("number_of_episodes")) or sum(s["episodes"] for s in seasons if s["number"] > 0)
    return out


def episodes(raw: dict, today: date | None = None) -> list[dict]:
    """TMDB season -> ordered episode list. `aired` is False for episodes with no (or a future) air date."""
    today = today or date.today()
    out, seen = [], set()
    for e in (raw.get("episodes") or []) if isinstance(raw, dict) else []:
        if not isinstance(e, dict):
            continue
        n = _int(e.get("episode_number"))
        if n <= 0 or n in seen:
            continue
        seen.add(n)
        air = _text(e.get("air_date"), 10)
        try:
            aired = bool(air) and date.fromisoformat(air) <= today
        except ValueError:
            aired = False
        out.append({"number": n, "name": _text(e.get("name"), 200) or f"Episode {n}", "overview": _text(e.get("overview"), 600),
                    "still": img_path(e.get("still_path")), "runtime": _int(e.get("runtime")), "air_date": air, "aired": aired})
    out.sort(key=lambda x: x["number"])
    return out


# ------------------------------------------------------------------ playback links
def play_url(host: str, kind: str, imdb: str, season: int | None = None, episode: int | None = None) -> str:
    """Canonical link that the existing HDPlay4u provider understands (same shapes as its README). "" if impossible."""
    host = (host or "").strip().lower()
    if not host or not IMDB_ID.match(imdb or "") or not re.fullmatch(r"[a-z0-9.\-]+", host):
        return ""
    if kind == "movie":
        return f"https://{host}/watch/{imdb}"
    if kind == "tv" and season is not None and episode is not None and 0 <= season <= 999 and 1 <= episode <= 9999:
        return f"https://{host}/series/{imdb}/s-{season:02d}/ep-{episode:02d}"
    return ""


def title_link(kind: str, tid: int) -> str:
    """Saved-section entry for a title (not a stream): the app opens the title page for it."""
    return f"fx://{kind}/{int(tid)}"


def parse_title_link(url: str) -> tuple[str, int] | None:
    m = re.fullmatch(r"fx://(movie|tv)/(\d{1,9})", url or "")
    return (m.group(1), int(m.group(2))) if m else None


# ------------------------------------------------------------------ admin settings (stored under settings.discover)
DEFAULTS = {
    "movies_enabled": False, "series_enabled": True, "series_india": True,  # movies are off until the admin switches them on
    "movies_count": DEFAULT_COUNT, "series_count": DEFAULT_COUNT,
    "auto_update": False, "india_auto_movies": False, "update_hours": 24,
    "featured_enabled": True, "featured": [],
    "order": {"movie": [], "tv": []}, "excluded": {"movie": [], "tv": []},
}


def _ids(v, limit=MAX_CURATED) -> list[int]:
    out: list[int] = []
    for x in v if isinstance(v, list) else []:
        n = _int(x, 0)
        if n > 0 and n not in out:
            out.append(n)
    return out[:limit]


def norm_settings(raw) -> dict:
    """Stored (or partial / garbage) discover settings -> a complete, clamped dict. Never raises."""
    r = raw if isinstance(raw, dict) else {}
    order = r.get("order") if isinstance(r.get("order"), dict) else {}
    excl = r.get("excluded") if isinstance(r.get("excluded"), dict) else {}
    feats, seen = [], set()
    for f in r.get("featured") if isinstance(r.get("featured"), list) else []:
        k, i = (f.get("kind"), _int(f.get("id"))) if isinstance(f, dict) else (None, 0)
        if k in KINDS and i > 0 and (k, i) not in seen:
            seen.add((k, i))
            feats.append({"kind": k, "id": i})
    flag = lambda k: bool(r[k]) if k in r else DEFAULTS[k]  # noqa: E731
    clamp = lambda v, lo, hi, d: max(lo, min(hi, _int(v, d))) if v is not None else d  # noqa: E731
    return {
        "movies_enabled": flag("movies_enabled"), "series_enabled": flag("series_enabled"), "series_india": flag("series_india"),
        "movies_count": clamp(r.get("movies_count"), 1, MAX_COUNT, DEFAULT_COUNT),
        "series_count": clamp(r.get("series_count"), 1, MAX_COUNT, DEFAULT_COUNT),
        "auto_update": False, "india_auto_movies": flag("india_auto_movies"), "update_hours": clamp(r.get("update_hours"), 1, 168, 24),
        "featured_enabled": flag("featured_enabled"), "featured": feats[:MAX_FEATURED],
        "order": {k: _ids(order.get(k)) for k in KINDS}, "excluded": {k: _ids(excl.get(k)) for k in KINDS},
    }


def json_catalog_settings(raw) -> dict:
    """The deployed movie catalog accepts only successful admin JSON imports."""
    s = norm_settings(raw)
    s["json_movie_ids"] = _ids(raw.get("json_movie_ids") if isinstance(raw, dict) else None)
    permitted = set(s["json_movie_ids"])
    s["india_auto_movies"] = False
    s["order"]["movie"] = [i for i in s["order"]["movie"] if i in permitted]
    s["excluded"]["movie"] = [i for i in s["excluded"]["movie"] if i in permitted]
    s["featured"] = [f for f in s["featured"] if f["kind"] != "movie" or f["id"] in s["order"]["movie"]]
    return s


def interleave(a: list[dict], b: list[dict]) -> list[dict]:
    """a1 b1 a2 b2 ... without duplicates (used to mix popular Indian series into the global popular list)."""
    out, seen = [], set()
    for i in range(max(len(a), len(b))):
        for src in (a, b):
            if i < len(src) and src[i]["id"] not in seen:
                seen.add(src[i]["id"])
                out.append(src[i])
    return out


def kind_enabled(s: dict, kind: str) -> bool:
    return s["movies_enabled"] if kind == "movie" else s["series_enabled"]


def kind_count(s: dict, kind: str) -> int:
    return s["movies_count"] if kind == "movie" else s["series_count"]


def merge_list(kind: str, auto: list[dict], pinned: list[dict], s: dict) -> list[dict]:
    """Only explicitly selected titles, in the stored order; never fill empty slots."""
    excluded = set(s["excluded"][kind])
    by_id = {it["id"]: it for it in pinned if it}
    selected = [by_id[tid] for tid in s["order"][kind] if tid in by_id and tid not in excluded]
    if kind == "movie" and s.get("india_auto_movies"):
        seen = excluded | {it["id"] for it in selected}
        for it in auto:
            if len(selected) >= s["movies_count"]:
                break
            if it["id"] not in seen:
                selected.append(it)
                seen.add(it["id"])
    return selected


def paginate(items: list, page: int, limit: int) -> dict:
    limit = max(1, min(int(limit or 24), 50))
    pages = max(1, -(-len(items) // limit))
    page = max(1, min(int(page or 1), pages))
    return {"items": items[(page - 1) * limit: page * limit], "page": page, "pages": pages, "total": len(items)}


# ------------------------------------------------------------------ watch progress
def progress_state(row: dict | None) -> dict:
    """History row -> what the UI needs for one episode / movie."""
    row = row or {}
    dur, pos = _num(row.get("duration")), _num(row.get("position"))
    return {"position": round(pos, 1), "duration": round(dur, 1), "finished": bool(row.get("finished")), "started": bool(row)}


def next_episode(seasons: list[dict], season: int, episode: int) -> tuple[int, int] | None:
    """Episode after (season, episode) using the season list's episode counts, skipping Specials."""
    real = [s for s in seasons if s["number"] > 0]
    cur = next((s for s in real if s["number"] == season), None)
    if cur and episode < cur["episodes"]:
        return season, episode + 1
    later = [s for s in real if s["number"] > season]
    return (later[0]["number"], 1) if later else None


def latest_watched(rows: list[dict], parse) -> dict | None:
    """Newest history row of a series. `parse(url)` -> (season, episode) or None."""
    best = None
    for r in rows:
        se = parse(r.get("url", ""))
        if se and (best is None or _num(r.get("updated_at")) > _num(best["row"].get("updated_at"))):
            best = {"season": se[0], "episode": se[1], "row": r}
    return best
