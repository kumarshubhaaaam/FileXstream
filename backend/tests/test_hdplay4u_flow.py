"""Flow test with network faked: config gating, credits-safe errors, API + embed paths, toggle."""
import asyncio, json, os, sys, types, unittest

os.environ["SECRET_KEY"] = "unit-test-secret-key-123456"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class UnsafeURL(Exception): pass


MODE = {}
CALLS = []


async def safe_request(method, url, headers=None, timeout=None, read_limit=0):
    CALLS.append((url, headers))
    if MODE.get("raise"): raise MODE["raise"]
    st = MODE.get("http", 200)
    raw = MODE["raw"] if "raw" in MODE else json.dumps(MODE.get("body", {})).encode()
    return types.SimpleNamespace(status_code=st, headers=MODE.get("headers", {})), raw, url


async def validate_url(u):
    if "10.0.0.1" in u or u.startswith("http://169."): raise UnsafeURL("no")
    return u, "h", ["1.1.1.1"]


sys.modules["app.ssrf"] = types.SimpleNamespace(UnsafeURL=UnsafeURL, safe_request=safe_request, validate_url=validate_url)
from app import hdplay4u  # noqa: E402
from app.config import settings  # noqa: E402
from app.providers import PROVIDERS, ResolveError, detect_provider, resolve  # noqa: E402
import dataclasses  # noqa: E402

run = asyncio.run
EP = "https://hdplay4u.tv/series/tt12004706/s-05/ep-01"
MOV = "https://hdplay4u.tv/movie/tt0111161"


def cfg(**kw):
    base = dict(hdplay4u_embed_movie="", hdplay4u_embed_episode="", hdplay4u_api_base="", hdplay4u_api_key="", hdplay4u_embed_check=False, hdplay4u_meta=False, public_url="https://app.example")
    base.update(kw)
    for k, v in base.items():
        object.__setattr__(settings, k, v)  # frozen dataclass: tests only
    hdplay4u._cache.clear(); CALLS.clear(); MODE.clear()


def err(url, enabled=None):
    try:
        run(resolve(url, enabled or {}))
    except ResolveError as e:
        return e
    raise AssertionError("expected ResolveError")


class Flow(unittest.TestCase):
    def setUp(self): cfg()

    def test_registered_and_detected(self):
        self.assertIn("hdplay4u", PROVIDERS)
        self.assertEqual(detect_provider(EP), "hdplay4u")
        self.assertEqual(detect_provider("https://www.hdplay4u.tv/series/tt12004706/s-01/ep-08"), "hdplay4u")
        self.assertEqual(detect_provider("https://savefiles.com/ABCD1234"), "savefiles")
        self.assertEqual(detect_provider("https://youtu.be/dQw4w9WgXcQ"), "youtube")
        self.assertEqual(detect_provider("https://x.com/a.mp4"), "mp4")

    def test_unconfigured_is_clear_unsupported(self):
        e = err(MOV)
        self.assertEqual((e.code, e.provider), ("unsupported", "hdplay4u")); self.assertIn("not available", str(e)); self.assertFalse(CALLS)

    def test_disabled_toggle(self):
        cfg(hdplay4u_embed_movie="https://embed.example/m/{imdb}")
        self.assertEqual(err(MOV, {"hdplay4u": False}).code, "disabled")

    def test_bad_link(self):
        cfg(hdplay4u_embed_movie="https://embed.example/m/{imdb}")
        self.assertEqual(err("https://hdplay4u.tv/series/tt12004706").code, "unsupported")
        self.assertEqual(err("https://hdplay4u.tv/about").code, "unsupported")

    def test_embed_movie_and_episode(self):
        cfg(hdplay4u_embed_movie="https://embed.example/m/{imdb}", hdplay4u_embed_episode="https://embed.example/t/{imdb}/{season}/{episode}")
        pb = run(resolve(MOV, {}))
        self.assertEqual((pb.provider, pb.kind, pb.src, pb.source_url), ("hdplay4u", "embed", "https://embed.example/m/tt0111161", MOV))
        pb = run(resolve(EP, {}))
        self.assertEqual(pb.src, "https://embed.example/t/tt12004706/5/1"); self.assertIn("S05E01", pb.title)

    def test_episode_without_episode_embed(self):
        cfg(hdplay4u_embed_movie="https://embed.example/m/{imdb}")
        self.assertEqual(err(EP).code, "unsupported")

    def test_embed_http_rejected_and_ssrf(self):
        cfg(hdplay4u_embed_movie="http://embed.example/m/{imdb}")
        self.assertEqual(err(MOV).code, "unsupported")
        cfg(hdplay4u_embed_movie="https://10.0.0.1/m/{imdb}")
        self.assertEqual(err(MOV).code, "blocked")

    def test_embed_probe_404(self):
        cfg(hdplay4u_embed_movie="https://embed.example/m/{imdb}", hdplay4u_embed_check=True)
        MODE["http"] = 404
        self.assertEqual(err(MOV).code, "expired")
        MODE["http"] = 403  # bot-blocked probe must not fail playback
        self.assertEqual(run(resolve(MOV, {})).kind, "embed")

    def test_api_hls_and_key_header(self):
        cfg(hdplay4u_api_base="https://api.example", hdplay4u_api_key="K123")
        MODE["body"] = {"result": {"title": "Show", "hls": "https://cdn.example/a.m3u8", "poster": "https://cdn.example/p.jpg"}}
        pb = run(resolve(EP, {}))
        self.assertEqual((pb.kind, pb.src, pb.title), ("hls", "https://cdn.example/a.m3u8", "Show"))
        url, hdrs = CALLS[0]
        self.assertEqual(url, "https://api.example/tv/tt12004706/5/1"); self.assertEqual(hdrs["X-API-Key"], "K123"); self.assertNotIn("K123", url)
        run(resolve(EP, {})); self.assertEqual(len(CALLS), 1)  # cached

    def test_api_errors(self):
        cfg(hdplay4u_api_base="https://api.example", hdplay4u_api_key="K123")
        for status, code in ((404, "expired"), (401, "forbidden"), (429, "rate_limited"), (500, "unreachable")):
            hdplay4u._cache.clear(); MODE["http"] = status
            e = err(MOV); self.assertEqual(e.code, code, status); self.assertNotIn("K123", str(e))
        MODE.clear(); MODE["raise"] = RuntimeError("boom K123")
        e = err(MOV); self.assertEqual(e.code, "unreachable"); self.assertNotIn("K123", str(e))

    def test_api_no_stream_and_blocked_stream(self):
        cfg(hdplay4u_api_base="https://api.example", hdplay4u_api_key="K")
        MODE["body"] = {"sources": []}
        self.assertEqual(err(MOV).code, "unsupported")
        MODE["body"] = {"hls": "https://10.0.0.1/a.m3u8"}
        self.assertEqual(err(MOV).code, "blocked")

    def test_api_fallback_to_embed_on_transient_error(self):
        cfg(hdplay4u_api_base="https://api.example", hdplay4u_api_key="K", hdplay4u_embed_movie="https://embed.example/m/{imdb}")
        MODE["http"] = 500
        self.assertEqual(run(resolve(MOV, {})).kind, "embed")
        hdplay4u._cache.clear(); MODE["http"] = 404  # definite "gone": no fallback
        self.assertEqual(err(MOV).code, "expired")

    def test_embed_blocked_by_provider_headers(self):
        cfg(hdplay4u_embed_movie="https://embed.example/m/{imdb}", hdplay4u_embed_check=True)
        MODE["headers"] = {"X-Frame-Options": "SAMEORIGIN"}
        e = err(MOV); self.assertEqual(e.code, "forbidden"); self.assertIn("embed", str(e).lower())
        MODE["headers"] = {"Content-Security-Policy": "frame-ancestors https://app.example"}
        self.assertEqual(run(resolve(MOV, {})).kind, "embed")

    def test_meta_title_and_missing_episode(self):
        cfg(hdplay4u_embed_episode="https://hdplay4u.tv/series/{imdb}/s-{season2}/ep-{episode2}", hdplay4u_embed_movie="https://hdplay4u.tv/m/{imdb}", hdplay4u_meta=True)
        MODE["raw"] = b'<meta property="og:title" content="Panchayat S05E01: Ghaayal Sher \xe2\x80\x94 HDPlay4u"><meta property="og:image" content="https://image.tmdb.org/p.jpg">'
        pb = run(resolve(EP, {}))
        self.assertEqual((pb.kind, pb.src, pb.title, pb.thumbnail), ("embed", EP, "Panchayat S05E01: Ghaayal Sher", "https://image.tmdb.org/p.jpg"))
        hdplay4u._cache.clear(); MODE["http"] = 404
        self.assertEqual(err(EP).code, "expired")

    def test_default_episode_embed_matches_site_iframe(self):
        # no env at all: the template shipped in config is the exact src the HDPlay4u site gives for its iframe
        from app import config
        object.__setattr__(settings, "hdplay4u_embed_episode", config.Settings().hdplay4u_embed_episode)
        pb = run(resolve("https://hdplay4u.tv/series/tt5753856/s-01/ep-06", {}))
        self.assertEqual((pb.kind, pb.src), ("embed", "https://hdplay4u.tv/series/tt5753856/s-01/ep-06"))
        self.assertEqual(err("https://hdplay4u.tv/movie/tt0111161").code, "unsupported")  # movie embed not configured

    def test_embed_origins(self):
        cfg(hdplay4u_embed_movie="https://embed.example/m/{imdb}", hdplay4u_embed_episode="http://bad.example/{imdb}")
        self.assertEqual(hdplay4u.embed_origins(), ["https://embed.example"])


if __name__ == "__main__":
    unittest.main()
