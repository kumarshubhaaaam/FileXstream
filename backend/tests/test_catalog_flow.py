"""Catalog service flow with TMDB / OMDb / MongoDB faked: first load, caching, curation, failures, IMDb ratings."""
import asyncio, copy, json, os, sys, types, unittest
from unittest import mock

os.environ["SECRET_KEY"] = "unit-test-secret-key-123456"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# ---- fakes. Everything under app.* is swapped out while this file imports the code under test and restored right after,
# so other test files (which stub app.db / app.ssrf / app.settings_store differently) never see these stubs.
import app as _pkg  # noqa: E402


def _app_modules():
    return {k: v for k, v in sys.modules.items() if k.startswith("app.")}


_snapshot = _app_modules()
_attrs = {k[4:]: getattr(_pkg, k[4:]) for k in _snapshot if k.count(".") == 1 and hasattr(_pkg, k[4:])}
for _k in _snapshot:
    sys.modules.pop(_k)
    if _k.count(".") == 1 and hasattr(_pkg, _k[4:]): delattr(_pkg, _k[4:])


class UnsafeURL(Exception): pass


CALLS: list[str] = []
MODE: dict = {}


def _popular(kind, page):
    key = "title" if kind == "movie" else "name"
    date = "release_date" if kind == "movie" else "first_air_date"
    base = (1000 if kind == "movie" else 5000) + page * 100
    res = [{"id": base + i, key: f"{kind} {base + i}", date: "2020-05-01", "poster_path": f"/p{base + i:06d}.jpg", "vote_average": 7.5, "vote_count": 100} for i in range(20)]
    res[3]["poster_path"] = None  # not showable: must be skipped
    return {"page": page, "results": res}


def _detail(kind, tid):
    d = {"id": tid, ("title" if kind == "movie" else "name"): f"{kind} {tid}", "poster_path": f"/p{tid:06d}.jpg", "backdrop_path": f"/b{tid:06d}.jpg",
         "overview": "About it.", "vote_average": 7.5, "vote_count": 100, "genres": [{"name": "Drama"}],
         "credits": {"cast": [{"id": 71, "name": "Test Actor", "character": "Lead", "profile_path": "/abc123.jpg"}, {"id": 72, "name": "Second Actor", "character": "Friend"}]}}
    if kind == "movie":
        d.update(release_date=MODE.get("movie_dates", {}).get(tid, "2020-05-01"), runtime=100, imdb_id=f"tt{tid:07d}")
    else:
        d.update(first_air_date="2020-05-01", external_ids={"imdb_id": f"tt{tid:07d}"}, number_of_seasons=2, number_of_episodes=5, episode_run_time=[40],
                 seasons=[{"season_number": 1, "episode_count": 2}, {"season_number": 2, "episode_count": 3}])
    if kind == "movie":
        d.update(MODE.get("movie_overrides", {}).get(tid, {}))
    return d


async def safe_request(method, url, headers=None, timeout=None, read_limit=0):
    from urllib.parse import urlsplit, parse_qs
    CALLS.append(url)
    if MODE.get("raise"): raise MODE["raise"]
    p = urlsplit(url); q = parse_qs(p.query); path = p.path
    st, body = 200, {}
    if "omdbapi" in p.netloc:
        body = MODE.get("omdb", {}).get(q["i"][0], {"Response": "False"})
    elif MODE.get("http"):
        st = MODE["http"] if not MODE.get("http_once") else MODE.pop("http")
        if MODE.get("http_once"): MODE.pop("http_once", None)
    if st == 200 and "omdbapi" not in p.netloc:
        parts = path.replace("/3/", "/").strip("/").split("/")
        if parts[1] == "popular": body = _popular(parts[0], int(q["page"][0]))
        elif parts == ["discover", "movie"]:
            assert q["watch_region"] == ["IN"] and q["include_adult"] == ["false"]
            assert q["sort_by"] == ["popularity.desc"]
            body = _popular("movie", int(q["page"][0]))
            body["results"][0]["adult"] = True
        elif parts[0] == "discover":
            pg = int(q["page"][0]); assert q["with_origin_country"] == ["IN"]
            body = {"results": [{"id": 9000 + pg * 100 + i, "name": f"Indian {pg}-{i}", "first_air_date": "2021-01-01", "poster_path": f"/i{9000 + pg * 100 + i:06d}.jpg", "vote_average": 8, "vote_count": 50} for i in range(20)]}
        elif parts[0] == "search": body = {"results": [_detail(parts[1], 77)]}
        elif parts[0] == "find":
            assert q["external_source"] == ["imdb_id"]
            body = {"movie_results": [_detail("movie", 77), {**_detail("movie", 78), "adult": True}], "tv_results": [_detail("tv", 88)]}
        elif len(parts) == 4 and parts[2] == "season":
            n = int(parts[3]); body = {"name": f"Season {n}", "episodes": [{"episode_number": i, "name": f"Ep {i}", "air_date": ("2999-01-01" if MODE.get("future") == i else "2020-01-0%d" % i), "runtime": 40, "still_path": f"/s{i:06d}.jpg"} for i in range(1, 4)]}
        elif len(parts) == 2:
            if int(parts[1]) in MODE.get("missing", ()): st, body = 404, {}
            else: body = _detail(parts[0], int(parts[1]))
    return types.SimpleNamespace(status_code=st, headers={}), json.dumps(body).encode(), url


async def validate_url(u): return u, "h", ["1.1.1.1"]


def _match(doc, flt):
    import re
    for k, want in flt.items():
        have = doc.get(k)
        if isinstance(want, dict) and "$in" in want:
            if have not in want["$in"]: return False
        elif isinstance(want, dict) and "$regex" in want:
            if not re.search(want["$regex"], have or ""): return False
        elif have != want: return False
    return True


class _Cursor:
    def __init__(self, rows): self.rows = rows
    async def to_list(self, n): return copy.deepcopy(self.rows[:n])


class Col:
    def __init__(self): self.docs = {}
    def find(self, flt): return _Cursor([d for d in self.docs.values() if _match(d, flt)])
    async def find_one(self, flt):
        if set(flt) == {"_id"}:
            d = self.docs.get(flt["_id"])
        else:
            d = next((x for x in self.docs.values() if _match(x, flt)), None)
        return copy.deepcopy(d) if d is not None else None
    async def update_one(self, flt, upd, upsert=False):
        i = flt["_id"]; d = self.docs.get(i)
        if d is None:
            if not upsert: return
            d = self.docs[i] = {"_id": i, **copy.deepcopy(upd.get("$setOnInsert", {}))}
        for k, v in upd.get("$set", {}).items():
            parent = d
            parts = k.split(".")
            for part in parts[:-1]: parent = parent.setdefault(part, {})
            parent[parts[-1]] = copy.deepcopy(v)
    async def update_many(self, flt, upd):
        for i in flt["_id"]["$in"]:
            if i in self.docs: self.docs[i].update(upd["$set"])


class DB:
    def __init__(self): self.c = {}
    def __getattr__(self, n): return self.c.setdefault(n, Col())


_db = DB()
class HTTPException(Exception):
    def __init__(self, status_code, detail=None): super().__init__(detail); self.status_code, self.detail = status_code, detail


class _Router:
    def __init__(self, **kw): pass
    def get(self, *a, **k): return lambda f: f
    post = put = delete = get


_fastapi_before = sys.modules.get("fastapi")
sys.modules["fastapi"] = types.SimpleNamespace(APIRouter=_Router, Depends=lambda f=None: None, HTTPException=HTTPException, Response=object)
import hashlib  # noqa: E402
sys.modules["app.api"] = types.SimpleNamespace(video_key=lambda u: hashlib.sha1(u.strip().encode()).hexdigest()[:20])
sys.modules["app.security"] = types.SimpleNamespace(current_user=None, admin_required=None, rate_limit=lambda *a, **k: None)
sys.modules["app.ssrf"] = types.SimpleNamespace(UnsafeURL=UnsafeURL, safe_request=safe_request, validate_url=validate_url)
sys.modules["app.db"] = types.SimpleNamespace(get_db=lambda: _db, ping=None, ensure_indexes=None)
from app import catalog, catalog_core as cc, discover, hdplay4u, admin_catalog  # noqa: E402
from app.config import settings  # noqa: E402
import app.settings_store as _store  # noqa: E402  (the real store, running on the fake DB)

for _k in _app_modules():  # drop my stubbed copies, put every other file's modules back as they were
    sys.modules.pop(_k)
    if _k.count(".") == 1 and hasattr(_pkg, _k[4:]): delattr(_pkg, _k[4:])
sys.modules.update(_snapshot)
if _fastapi_before is not None: sys.modules["fastapi"] = _fastapi_before
else: sys.modules.pop("fastapi", None)
for _k, _v in _attrs.items(): setattr(_pkg, _k, _v)

run = asyncio.run


def cfg(**kw):
    base = dict(tmdb_api_key="k-secret-123", tmdb_access_token="", omdb_api_key="")
    base.update(kw)
    for k, v in base.items(): object.__setattr__(settings, k, v)


class Flow(unittest.TestCase):
    def setUp(self):
        _db.c.clear(); CALLS.clear(); MODE.clear(); catalog.invalidate(); _store._cache = None
        cfg()
        self._sleep = mock.patch.object(catalog.asyncio, "sleep", new=mock.AsyncMock()); self._sleep.start()
        run(catalog.save_discover(lambda s: s.update(movies_enabled=True, series_india=False)))  # most tests exercise both sections, global lists only

    def tearDown(self):
        self._sleep.stop(); cfg(tmdb_api_key="", tmdb_access_token="", omdb_api_key="")

    def test_legacy_auto_catalog_is_hidden_and_import_is_only_source_of_selection(self):
        run(catalog.refresh("movie", enrich=False))
        # Simulate old production settings with an automatic list and a manual featured pick.
        run(_store.update_settings({"discover": {"movies_enabled": True, "india_auto_movies": True,
             "order": {"movie": [777], "tv": []}, "featured": [{"kind": "movie", "id": 777}]}}))
        catalog.invalidate()
        self.assertEqual(run(catalog.home())["movies"]["total"], 0)
        self.assertEqual(run(catalog.home())["featured"], [])
        with self.assertRaises(HTTPException): run(admin_catalog.refresh(admin_catalog.RefreshIn(kind="movie")))
        with self.assertRaises(HTTPException): run(admin_catalog.update(admin_catalog.SettingsIn(india_auto_movies=True)))
        with self.assertRaises(HTTPException): run(admin_catalog.add("movie", admin_catalog.TitleIn(id=777)))
        with self.assertRaises(HTTPException): run(admin_catalog.restore("movie", 777))
        self.import_movies(1101, 1102)
        self.assertEqual([i["id"] for i in run(catalog.home())["movies"]["items"]], [1101, 1102])
        self.assertEqual([i["id"] for i in run(catalog.browse("movie", 1, 24))["items"]], [1101, 1102])
        run(admin_catalog.remove("movie", 1101))
        self.assertEqual([i["id"] for i in run(catalog.home())["movies"]["items"]], [1102])
        self.import_movies(1101)
        self.assertEqual([i["id"] for i in run(catalog.home())["movies"]["items"]], [1102, 1101])
        self.assertFalse(cc.json_catalog_settings(run(_store.get_settings()).get("discover"))["india_auto_movies"])

    def import_movies(self, *ids):
        raw = json.dumps({str(i): {"mode": "stream", "url": f"https://media.example.com/{i}.mp4"} for i in ids})
        return run(admin_catalog.import_movie_sources(admin_catalog.BulkMovieSourcesIn(json_text=raw, rights_confirmed=True)))

    def test_upcoming_split_browse_featured_and_release_transition(self):
        MODE["movie_dates"] = {1102: "2999-02-01", 1103: "2999-01-01"}
        self.import_movies(1101, 1102, 1103)
        run(catalog.save_discover(lambda s: s.update(featured=[{"kind": "movie", "id": 1102}])))
        h = run(catalog.home())
        self.assertEqual([x["id"] for x in h["movies"]["items"]], [1101])
        self.assertEqual([x["id"] for x in h["upcoming"]["items"]], [1103, 1102])
        self.assertEqual(h["featured"], [])
        self.assertEqual([x["id"] for x in run(catalog.browse("upcoming", 1, 24))["items"]], [1103, 1102])
        self.assertEqual([x["id"] for x in run(catalog.browse("movie", 1, 24))["items"]], [1101])
        # Simulate metadata refresh after a date change, with old cache fields missing.
        doc = _db.catalog_titles.docs["movie:1102"]
        doc["slim"].pop("date")
        doc["detail"].pop("date")
        doc["detail_at"] = 0
        MODE["movie_dates"][1102] = "2020-01-01"
        catalog.invalidate()
        h = run(catalog.home())
        self.assertEqual([x["id"] for x in h["movies"]["items"]], [1101, 1102])
        self.assertEqual([x["id"] for x in h["upcoming"]["items"]], [1103])

    def test_import_missing_metadata_skips_only_unavailable_id(self):
        MODE["missing"] = {424242}
        out = self.import_movies(1101, 424242)
        self.assertEqual(out["selected"], [1101])
        self.assertEqual(out["metadata_failed"][0]["id"], 424242)
        self.assertEqual(run(catalog.home())["movies"]["total"], 1)
        self.assertIsNotNone(run(discover.sources.get("movie", 1101)))
        self.assertIsNone(run(discover.sources.get("movie", 424242)))

    def test_partial_metadata_and_unknown_release(self):
        MODE["movie_overrides"] = {1101: {"poster_path": None, "overview": "", "vote_count": 0},
                                   1102: {"release_date": "", "poster_path": None}}
        out = self.import_movies(1101, 1102)
        self.assertEqual(out["selected"], [1101, 1102])
        self.assertEqual(out["partial_metadata"], [1101, 1102])
        h = run(catalog.home())
        self.assertEqual(h["movies"]["items"][0]["poster"], "")
        self.assertEqual(h["upcoming"]["items"][0]["id"], 1102)
        self.assertTrue(h["upcoming"]["items"][0]["release_pending"])

    def test_legacy_cache_refresh_india_release_even_if_global_released(self):
        self.import_movies(1101)
        doc = _db.catalog_titles.docs["movie:1101"]
        doc.pop("release_meta_version")
        MODE["movie_overrides"] = {1101: {"status": "Released", "release_dates": {"results": [
            {"iso_3166_1": "IN", "release_dates": [{"type": 1, "release_date": "2020-01-01T00:00:00.000Z"},
                                                   {"type": 3, "release_date": "2999-01-01T00:00:00.000Z"}]}
        ]}}}
        catalog.invalidate()
        h = run(catalog.home())
        self.assertEqual(h["movies"]["total"], 0)
        self.assertEqual(h["upcoming"]["items"][0]["date"], "2999-01-01")
        self.assertTrue(h["upcoming"]["items"][0]["upcoming"])
        self.assertEqual(run(catalog.browse("upcoming", 1, 24))["total"], 1)
        self.assertEqual(run(catalog.detail("movie", 1101))["date"], "2999-01-01")

    def test_cast_and_old_cache_upgrade(self):
        d = run(catalog.detail("movie", 77))
        self.assertEqual(d["cast"], [{"id": 71, "name": "Test Actor", "character": "Lead", "profile": "/abc123.jpg"},
                                     {"id": 72, "name": "Second Actor", "character": "Friend", "profile": ""}])
        self.assertTrue(any("append_to_response=credits" in u for u in CALLS))
        n = len(CALLS)
        run(catalog.detail("movie", 77)); self.assertEqual(len(CALLS), n)
        _db.catalog_titles.docs["movie:77"]["detail"].pop("cast")
        self.assertEqual(run(catalog.detail("movie", 77))["cast"], d["cast"])
        self.assertEqual(len(CALLS), n+1)

    def test_movies_off_by_default_series_on(self):
        _db.c.clear(); catalog.invalidate(); _store._cache = None
        h = run(catalog.home())
        self.assertEqual((h["movies"], h["series"]["total"]), (None, 0))

    def test_old_automatic_list_is_never_displayed(self):
        run(catalog.refresh("tv", enrich=False))
        self.assertEqual(run(catalog.home())["series"]["total"], 0)
        self.assertEqual(run(catalog.browse("tv", 1, 24))["total"], 0)

    def test_unconfigured_is_empty_and_makes_no_requests(self):
        cfg(tmdb_api_key="")
        h = run(catalog.home())
        self.assertEqual((h["configured"], h["movies"], h["series"]), (False, None, None))
        self.assertEqual(CALLS, [])

    def test_first_load_then_served_from_cache(self):
        h = run(catalog.home())
        self.assertEqual((h["movies"]["total"], h["series"]["total"], h["error"]), (0, 0, ""))
        catalog.invalidate(); run(catalog.home()); run(catalog.browse("movie", 1, 24))
        self.assertEqual(CALLS, [])

    def test_api_key_goes_in_the_query_or_bearer_never_in_errors(self):
        run(catalog.search("movie", "sample"))
        self.assertTrue(all("api_key=k-secret-123" in u for u in CALLS))
        cfg(tmdb_api_key="", tmdb_access_token="tok-abc"); CALLS.clear(); _db.c.clear(); catalog.invalidate()
        run(catalog.search("movie", "sample"))
        self.assertTrue(CALLS and not any("api_key" in u or "tok-abc" in u for u in CALLS))
        MODE["raise"] = RuntimeError("boom https://x?api_key=k-secret-123")
        with self.assertRaises(cc.CatalogError) as cm: run(catalog.tmdb("/movie/1"))
        self.assertNotIn("k-secret", cm.exception.message)

    def test_count_and_pagination(self):
        self.import_movies(*range(1,31))
        run(catalog.save_discover(lambda s: s.update(movies_count=1)))
        b = run(catalog.browse("movie", 2, 24))
        self.assertEqual((b["total"], b["pages"], len(b["items"])), (30, 2, 6))

    def test_disabled_section_is_hidden_and_not_browsable(self):
        run(catalog.save_discover(lambda s: s.update(series_enabled=False)))
        h = run(catalog.home())
        self.assertIsNone(h["series"]); self.assertIsNotNone(h["movies"])
        with self.assertRaises(cc.CatalogError): run(catalog.browse("tv", 1, 24))

    def test_admin_add_remove_reorder_featured(self):
        run(catalog.refresh("movie", enrich=False))
        self.import_movies(779, 778, 777)
        ids = lambda: [i["id"] for i in run(catalog.home())["movies"]["items"]]
        self.assertEqual(ids(), [779, 778, 777])
        run(admin_catalog.reorder("movie", admin_catalog.OrderIn(ids=[777, 779, 778])))
        self.assertEqual(ids(), [777, 779, 778])
        run(admin_catalog.featured(admin_catalog.FeaturedIn(items=[{"kind":"movie","id":777}])))
        self.assertEqual([f["id"] for f in run(catalog.home())["featured"]], [777])
        run(admin_catalog.remove("movie", 777))
        self.assertEqual(ids(), [779, 778])
        self.assertEqual(run(catalog.home())["featured"], [])
        self.assertEqual([r["id"] for r in run(catalog.admin_view("movie"))["removed"]], [777])
        run(admin_catalog.restore("movie", 777))
        self.assertEqual(ids(), [779, 778, 777])
        run(admin_catalog.reorder("movie", admin_catalog.OrderIn(ids=[])))
        self.assertEqual(ids(), [])
        self.assertEqual(run(catalog.browse("movie", 1, 24))["total"], 0)

    def test_clear_all_preserves_sources_and_stays_empty(self):
        self.import_movies(77)
        run(admin_catalog.add("tv", admin_catalog.TitleIn(id=77)))
        run(admin_catalog.clear(admin_catalog.RefreshIn(kind="movie")))
        h = run(catalog.home())
        self.assertEqual((h["movies"]["total"], h["series"]["total"]), (0, 1))
        run(admin_catalog.clear(admin_catalog.RefreshIn(kind="all")))
        h = run(catalog.home())
        self.assertEqual((h["movies"]["total"], h["series"]["total"], h["error"]), (0, 0, ""))
        self.assertTrue(run(discover.sources.get("movie",77))["links"])
        with self.assertRaises(HTTPException): run(admin_catalog.refresh(admin_catalog.RefreshIn()))
        self.import_movies(77)
        self.assertEqual(run(catalog.home())["movies"]["total"], 1)
        self.assertTrue(run(discover.sources.get("movie",77))["links"])

    def test_unknown_curated_title_is_skipped_not_fatal(self):
        MODE["missing"] = {424242}
        run(catalog.home())
        run(catalog.save_discover(lambda s: s["order"].__setitem__("movie", [424242])))
        items = run(catalog.home())["movies"]["items"]
        self.assertNotIn(424242, [i["id"] for i in items]); self.assertEqual(len(items), 0)

    def test_detail_cached_and_imdb_id_present(self):
        d = run(catalog.detail("tv", 5100)); n = len(CALLS)
        self.assertEqual((d["imdb_id"], [s["number"] for s in d["seasons"]]), ("tt0005100", [1, 2]))
        run(catalog.detail("tv", 5100)); self.assertEqual(len(CALLS), n)
        with self.assertRaises(cc.CatalogError) as cm: run(catalog.detail("movie", 0))
        self.assertEqual(cm.exception.code, "not_found")
        MODE["missing"] = {31}
        with self.assertRaises(cc.CatalogError) as cm: run(catalog.detail("movie", 31))
        self.assertEqual(cm.exception.code, "not_found")

    def test_season_cached(self):
        s = run(catalog.season(5100, 1)); n = len(CALLS)
        self.assertEqual((s["name"], [e["number"] for e in s["episodes"]]), ("Season 1", [1, 2, 3]))
        run(catalog.season(5100, 1)); self.assertEqual(len(CALLS), n)

    def test_imdb_ratings_real_and_labelled(self):
        cfg(omdb_api_key="omdb-k"); MODE["omdb"] = {"tt0001101": {"Response": "True", "imdbRating": "8.8", "imdbVotes": "1,234"}}
        d = run(catalog.detail("movie", 1101))
        self.assertEqual((d["rating"], d["rating_src"], d["imdb_votes"]), (8.8, "imdb", 1234))
        k = len(CALLS); run(catalog.detail("movie", 1101)); self.assertEqual(len(CALLS), k)  # rating cached for a week
        d2 = run(catalog.detail("movie", 1102))  # OMDb has nothing: stays an honest TMDB score
        self.assertEqual((d2["rating"], d2["rating_src"]), (7.5, "tmdb"))

    def test_enrich_updates_list_cards(self):
        run(catalog.refresh("movie", enrich=False))
        cfg(omdb_api_key="omdb-k"); MODE["omdb"] = {"tt0001100": {"Response": "True", "imdbRating": "9.1", "imdbVotes": "5"}}
        changed = run(catalog.enrich("movie"))
        self.assertEqual(changed, 1)
        self.import_movies(1100, 1101)
        cards = run(catalog.home())["movies"]["items"]
        top = next(c for c in cards if c["id"] == 1100)
        self.assertEqual((top["rating"], top["rating_src"]), (9.1, "imdb"))
        self.assertEqual(next(c for c in cards if c["id"] == 1101)["rating_src"], "tmdb")
        n = len(CALLS); run(catalog.enrich("movie")); self.assertEqual(len(CALLS), n)  # nothing re-requested within a week

    def test_failed_refresh_keeps_the_old_list(self):
        run(catalog.home())
        MODE["raise"] = OSError("down")
        with self.assertRaises(cc.CatalogError): run(catalog.refresh("movie"))
        self.assertEqual(run(catalog.home())["movies"]["total"], 0)
        self.assertTrue(_db.catalog.docs["movie"]["error"])
        MODE.clear(); run(catalog.refresh("movie"))
        self.assertEqual(_db.catalog.docs["movie"]["error"], "")

    def test_retry_on_429_then_success(self):
        MODE["http"], MODE["http_once"] = 429, True
        self.assertEqual(run(catalog.tmdb("/movie/popular", page=1))["page"], 1)

    def test_bad_key_is_a_clear_error(self):
        MODE["http"] = 401
        with self.assertRaises(cc.CatalogError) as cm: run(catalog.tmdb("/movie/popular"))
        self.assertEqual(cm.exception.code, "forbidden")

    def test_total_outage_on_first_load_is_not_hammered(self):
        MODE["raise"] = OSError("down")
        h = run(catalog.home())
        self.assertEqual((h["movies"]["total"], bool(h["error"])), (0, False))
        n = len(CALLS); catalog.invalidate(); run(catalog.home())
        self.assertEqual(len(CALLS), n)  # a failed load is retried by the scheduler, not on every visit

    def test_search(self):
        r = run(catalog.search("movie", "matrix"))
        self.assertEqual(r[0]["id"], 77); self.assertEqual(run(catalog.search("movie", "a")), [])

    def test_imdb_search(self):
        self.assertEqual([x["id"] for x in run(catalog.search("movie", "tt0000077"))], [77])
        self.assertEqual([x["id"] for x in run(catalog.search("tv", "TT0000088"))], [88])
        self.assertTrue(any("/find/tt0000088" in u for u in CALLS))

    def test_scheduler_due_logic(self):
        s = cc.norm_settings({"update_hours": 24, "movies_enabled": True})
        self.assertTrue(run(catalog._due("movie", s)))  # never loaded
        run(catalog.refresh("movie", enrich=False))
        self.assertFalse(run(catalog._due("movie", s)))
        _db.catalog.docs["movie"]["updated_at"] -= 25 * 3600
        self.assertTrue(run(catalog._due("movie", s)))
        self.assertFalse(run(catalog._due("movie", cc.norm_settings({"movies_enabled": False}))))

    def test_settings_roundtrip_through_the_real_store(self):
        run(catalog.save_discover(lambda s: s.update(movies_count=12, update_hours=6, auto_update=False)))
        s = cc.norm_settings(run(_store.get_settings(fresh=True)).get("discover"))
        self.assertEqual((s["movies_count"], s["update_hours"], s["auto_update"]), (12, 6, False))


class DiscoverApi(unittest.TestCase):
    """discover.py: playable flags, resume point, per-episode progress (history rows are the existing watch history)."""
    USER = {"tg_id": 42}
    R = lambda self: types.SimpleNamespace(headers={})  # noqa: E731

    def setUp(self):
        _db.c.clear(); CALLS.clear(); MODE.clear(); catalog.invalidate(); _store._cache = None
        cfg()
        for k, v in dict(hdplay4u_api_base="", hdplay4u_api_key="", hdplay4u_embed_movie="", hdplay4u_hosts=["hdplay4u.tv", "www.hdplay4u.tv"],
                         hdplay4u_embed_episode="https://hdplay4u.tv/series/{imdb}/s-{season2}/ep-{episode2}").items():
            object.__setattr__(settings, k, v)
        self._sleep = mock.patch.object(catalog.asyncio, "sleep", new=mock.AsyncMock()); self._sleep.start()

    def tearDown(self):
        self._sleep.stop(); cfg(tmdb_api_key="", tmdb_access_token="", omdb_api_key="")

    def hist(self, url, **kw):
        key = discover.video_key(url)
        _db.history.docs[key] = {"_id": key, "tg_id": 42, "key": key, "url": url, "position": 0, "duration": 0, "finished": False, "updated_at": 1, **kw}

    def title(self, kind, tid): return run(discover.title(kind, tid, self.R(), self.USER))

    def test_unreleased_title_disables_watch_even_with_saved_source(self):
        MODE["movie_dates"] = {1101: "2999-01-01"}
        run(discover.sources.save("movie", 1101, "movie", "stream", "https://media.example.com/owned.mp4"))
        d = self.title("movie", 1101)
        self.assertTrue(d["upcoming"])
        self.assertFalse(d["play"]["available"])
        self.assertEqual(d["play"]["url"], "")

    def test_manual_movie_source_and_remove(self):
        src = discover.sources
        url = "https://media.example.com/sample.mp4"
        run(src.start("movie", 1101))
        self.assertFalse(self.title("movie", 1101)["play"]["available"])
        run(src.save("movie", 1101, "movie", "stream", url))
        self.assertEqual(self.title("movie", 1101)["play"]["url"], url)
        run(src.start("movie", 1101))
        self.assertEqual(self.title("movie", 1101)["play"]["url"], url)
        run(_store.update_settings({"providers": {"mp4": False}}))
        self.assertFalse(self.title("movie", 1101)["play"]["available"])
        run(_store.update_settings({"providers": {"mp4": True}}))
        run(src.save("movie", 1101, "movie", "disabled", ""))
        self.assertFalse(self.title("movie", 1101)["play"]["available"])

    def test_licensed_bulk_movie_matches_and_manual_overrides(self):
        url = "https://media.example.com/owned.mp4"
        run(catalog.save_discover(lambda s: s.update(india_auto_movies=True)))
        with mock.patch.dict(os.environ, {"LICENSED_MOVIE_SOURCES_JSON": json.dumps({"1101": {"mode": "stream", "url": url}, "1103": {"mode": "embed", "url": "https://unapproved.example.com/player"}})}):
            self.assertEqual(self.title("movie", 1101)["play"]["url"], url)
            self.assertFalse(self.title("movie", 1102)["play"]["available"])
            self.assertFalse(self.title("movie", 1103)["play"]["available"])
            run(discover.sources.start("movie", 1101))
            self.assertEqual(self.title("movie", 1101)["play"]["url"], url)
            run(_store.update_settings({"blocked_hosts": ["media.example.com"]}))
            self.assertFalse(self.title("movie", 1101)["play"]["available"])
            run(_store.update_settings({"blocked_hosts": []}))
            run(discover.sources.save("movie", 1101, "movie", "disabled", ""))
            self.assertFalse(self.title("movie", 1101)["play"]["available"])

    def test_admin_json_import_live_and_preserve_manual(self):
        url = "https://media.example.com/owned.mp4"
        existing = "https://media.example.com/old.mp4"
        run(discover.sources.save("movie", 1102, "movie", "stream", existing))
        raw = json.dumps({"1101": {"mode": "stream", "url": url}, "1102": {"mode": "stream", "url": url}})
        b = admin_catalog.BulkMovieSourcesIn(json_text=raw, rights_confirmed=True)
        self.assertEqual(run(admin_catalog.import_movie_sources(b)), {"saved": [1101], "skipped": [1102], "selected": [1101]})
        self.assertEqual(self.title("movie", 1101)["play"]["url"], url)
        self.assertEqual(self.title("movie", 1102)["play"]["url"], existing)
        b.overwrite = True
        self.assertEqual(run(admin_catalog.import_movie_sources(b))["saved"], [1101, 1102])
        self.assertEqual(self.title("movie", 1102)["play"]["url"], url)

    def test_admin_json_import_rejects_invalid_before_writing(self):
        valid = {"mode": "stream", "url": "https://media.example.com/owned.mp4"}
        for raw, confirmed in [(json.dumps({"1101": valid}), False), ('not json', True), ('{"1101":{},"1101":{}}', True), (json.dumps({"1101": valid, "bad": valid}), True), (json.dumps({"1101": valid, "1102": {"mode": "embed", "url": "https://unapproved.example.com/player"}}), True)]:
            with self.assertRaises(HTTPException):
                run(admin_catalog.import_movie_sources(admin_catalog.BulkMovieSourcesIn(json_text=raw, rights_confirmed=confirmed)))
            self.assertIsNone(run(discover.sources.get("movie", 1101)))

    def test_admin_json_import_validates_approved_embed_and_dns(self):
        src = discover.sources
        url = "https://player.example.com/owned-film"
        raw = json.dumps({"1101": {"mode": "embed", "url": url}})
        b = admin_catalog.BulkMovieSourcesIn(json_text=raw, rights_confirmed=True)
        with mock.patch.dict(src.is_allowed.__globals__, {"settings": types.SimpleNamespace(external_embed_origins=["https://player.example.com"])}):
            with mock.patch.object(admin_catalog, "validate_url", side_effect=UnsafeURL("blocked")):
                with self.assertRaises(HTTPException): run(admin_catalog.import_movie_sources(b))
                self.assertIsNone(run(src.get("movie", 1101)))
            self.assertEqual(run(admin_catalog.import_movie_sources(b))["saved"], [1101])
            self.assertEqual(self.title("movie", 1101)["play"]["url"], url)

    def test_admin_json_import_keeps_environment_fallback(self):
        url = "https://media.example.com/owned.mp4"
        with mock.patch.dict(os.environ, {"LICENSED_MOVIE_SOURCES_JSON": json.dumps({"1103": {"mode": "stream", "url": url}})}):
            raw = json.dumps({"1101": {"mode": "stream", "url": url}})
            run(admin_catalog.import_movie_sources(admin_catalog.BulkMovieSourcesIn(json_text=raw, rights_confirmed=True)))
            self.assertEqual(self.title("movie", 1103)["play"]["url"], url)

    def test_licensed_bulk_approved_embed(self):
        src = discover.sources
        url = "https://player.example.com/owned-film"
        with mock.patch.dict(src.is_allowed.__globals__, {"settings": types.SimpleNamespace(external_embed_origins=["https://player.example.com"])}):
            with mock.patch.dict(os.environ, {"LICENSED_MOVIE_SOURCES_JSON": json.dumps({"1101": {"mode": "embed", "url": url}})}):
                self.assertEqual(self.title("movie", 1101)["play"]["url"], url)
        with mock.patch.dict(os.environ, {"LICENSED_MOVIE_SOURCES_JSON": "not JSON"}):
            self.assertIsNone(src.licensed_movie(1101))

    def test_manual_episode_sources_and_resume(self):
        src = discover.sources
        u1 = "https://media.example.com/episode1.mp4"
        u2 = "https://media.example.com/episode2.m3u8"
        run(src.save("tv", 5100, src.slot("tv", 1, 1), "stream", u1))
        run(src.save("tv", 5100, src.slot("tv", 1, 2), "stream", u2))
        p = self.title("tv", 5100)["play"]
        self.assertEqual(p["start"]["url"], u1)
        self.hist(u1, finished=True)
        self.assertEqual(self.title("tv", 5100)["play"]["resume"]["url"], u2)
        eps = run(discover.season(5100, 1, self.R(), self.USER))["episodes"]
        self.assertEqual([e["url"] for e in eps], [u1, u2, ""])
        run(_store.update_settings({"blocked_hosts": ["media.example.com"]}))
        self.assertFalse(self.title("tv", 5100)["play"]["available"])

    def test_manual_modes(self):
        src = discover.sources
        with mock.patch.dict(src.is_allowed.__globals__, {"settings": types.SimpleNamespace(external_embed_origins=["https://player.example.com"])}):
            self.assertEqual(src.provider_for("embed", "https://player.example.com/embed/123"), "external_embed")
            self.assertIsNone(src.provider_for("stream", "https://player.example.com/embed/123"))
            self.assertIsNone(src.provider_for("embed", "https://other.example.com/embed/123"))
            self.assertIsNone(src.provider_for("embed", "https://player.example.com/clip.mp4"))
            self.assertIsNone(src.provider_for("stream", "http://media.example.com/video.mp4"))

    def test_movie_needs_an_authorized_movie_source(self):
        d = self.title("movie", 1101)
        self.assertEqual((d["play"]["available"], d["play"]["url"]), (False, ""))
        self.assertIn("authorized", d["play"]["reason"])
        object.__setattr__(settings, "hdplay4u_embed_movie", "https://hdplay4u.tv/m/{imdb}")
        d = self.title("movie", 1101)
        self.assertEqual((d["play"]["available"], d["play"]["url"]), (True, "https://hdplay4u.tv/watch/tt0001101"))

    def test_movie_blocked_or_provider_off(self):
        object.__setattr__(settings, "hdplay4u_embed_movie", "https://hdplay4u.tv/m/{imdb}")
        run(_store.update_settings({"blocked_keys": [discover.video_key("https://hdplay4u.tv/watch/tt0001101")]}))
        self.assertIn("blocked", self.title("movie", 1101)["play"]["reason"])
        run(_store.update_settings({"blocked_keys": [], "providers": {"hdplay4u": False}}))
        _store._cache = None
        d = self.title("movie", 1101)
        self.assertEqual((d["play"]["available"], "disabled" in d["play"]["reason"]), (False, True))

    def test_movie_progress_from_history(self):
        object.__setattr__(settings, "hdplay4u_embed_movie", "https://hdplay4u.tv/m/{imdb}")
        self.hist("https://hdplay4u.tv/watch/tt0001101", position=600, duration=6000)
        p = self.title("movie", 1101)["play"]["progress"]
        self.assertEqual((p["position"], p["duration"], p["finished"], p["started"]), (600, 6000, False, True))

    def test_series_start_and_resume(self):
        d = self.title("tv", 5100)
        self.assertEqual((d["play"]["available"], d["play"]["start"]["url"], d["play"]["resume"]), (True, "https://hdplay4u.tv/series/tt0005100/s-01/ep-01", None))
        self.hist("https://hdplay4u.tv/series/tt0005100/s-01/ep-01", updated_at=10, finished=True)
        self.hist("https://hdplay4u.tv/series/tt0005100/s-01/ep-02", updated_at=20, position=300, duration=2400)
        self.hist("https://hdplay4u.tv/series/tt0009999/s-02/ep-01", updated_at=99)  # another series: ignored
        r = self.title("tv", 5100)["play"]["resume"]
        self.assertEqual((r["season"], r["episode"], r["after_finished"], r["position"], r["duration"]), (1, 2, False, 300, 2400))
        self.hist("https://hdplay4u.tv/series/tt0005100/s-01/ep-02", updated_at=30, finished=True)  # watched to the end -> next episode
        r = self.title("tv", 5100)["play"]["resume"]
        self.assertEqual((r["season"], r["episode"], r["after_finished"], r["position"], r["url"]), (2, 1, True, 0, "https://hdplay4u.tv/series/tt0005100/s-02/ep-01"))

    def test_series_last_episode_finished_has_no_resume(self):
        self.hist("https://hdplay4u.tv/series/tt0005100/s-02/ep-03", updated_at=5, finished=True)
        self.assertIsNone(self.title("tv", 5100)["play"]["resume"])

    def test_series_without_source_is_not_playable(self):
        object.__setattr__(settings, "hdplay4u_embed_episode", "")
        p = self.title("tv", 5100)["play"]
        self.assertEqual((p["available"], p["start"]), (False, None))

    def test_season_episodes_progress_and_unaired(self):
        self.hist("https://hdplay4u.tv/series/tt0005100/s-01/ep-02", position=100, duration=2400)
        self.hist("https://hdplay4u.tv/series/tt0005100/s-01/ep-01", finished=True)
        MODE["future"] = 3
        out = run(discover.season(5100, 1, self.R(), self.USER))
        eps = {e["number"]: e for e in out["episodes"]}
        self.assertEqual(out["available"], True)
        self.assertEqual((eps[1]["finished"], eps[1]["playable"]), (True, True))
        self.assertEqual((eps[2]["position"], eps[2]["duration"], eps[2]["started"], eps[2]["finished"]), (100, 2400, True, False))
        self.assertEqual((eps[3]["playable"], eps[3]["aired"], eps[3]["started"]), (False, False, False))  # future episode: no Watch
        self.assertEqual(eps[3]["url"], "https://hdplay4u.tv/series/tt0005100/s-01/ep-03")
        self.assertEqual(self.R().headers, {})

    def test_season_without_source_has_no_links(self):
        object.__setattr__(settings, "hdplay4u_embed_episode", "")
        out = run(discover.season(5100, 1, self.R(), self.USER))
        self.assertEqual((out["available"], any(e["playable"] or e["url"] for e in out["episodes"])), (False, False))
        self.assertTrue(out["reason"])

    def test_errors_map_to_http(self):
        MODE["missing"] = {31}
        with self.assertRaises(HTTPException) as cm: self.title("movie", 31)
        self.assertEqual(cm.exception.status_code, 404)
        with self.assertRaises(HTTPException) as cm: self.title("show", 1)
        self.assertEqual(cm.exception.status_code, 404)
        cfg(tmdb_api_key="")
        with self.assertRaises(HTTPException) as cm: self.title("movie", 1101)
        self.assertEqual(cm.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
