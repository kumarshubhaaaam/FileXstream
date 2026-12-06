import os, sys, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.hdplay4u_core import HDError, Target, build_url, frame_blocked, parse_api, parse_meta, parse_target  # noqa: E402

H = "https://hdplay4u.tv"


class Detect(unittest.TestCase):
    def test_movie(self):
        for u in (f"{H}/movie/tt0111161", f"{H}/watch/movie/TT0111161/", f"{H}/embed?imdb=tt0111161", f"{H}/x?id=tt0111161"):
            self.assertEqual(parse_target(u), Target("tt0111161"), u)

    def test_episode_formats(self):
        want = Target("tt0944947", 3, 9)
        for u in (f"{H}/tv/tt0944947/3/9", f"{H}/tv/tt0944947/3-9", f"{H}/tv/tt0944947/3x9", f"{H}/series/tt0944947/s03e09",
                  f"{H}/series/tt0944947/season-3/episode-9", f"{H}/tv/tt0944947/season/3/episode/9",
                  f"{H}/embed/tt0944947?season=3&episode=9", f"{H}/embed/tt0944947?s=3&e=9"):
            self.assertEqual(parse_target(u), want, u)

    def test_errors(self):
        for u in (f"{H}/movie/notanid", f"{H}/tv/tt0944947", f"{H}/tv/tt0944947/3/0", f"{H}/x/tt0944947?season=3",
                  f"{H}/x/tt0944947?season=abc&episode=1", f"{H}/tv/tt0944947/1000/1"):
            with self.assertRaises(HDError, msg=u):
                parse_target(u)

    def test_real_site_format(self):
        self.assertEqual(parse_target("https://hdplay4u.tv/series/tt12004706/s-05/ep-01"), Target("tt12004706", 5, 1))
        self.assertEqual(parse_target("https://hdplay4u.tv/series/tt12004706/s-01/ep-08"), Target("tt12004706", 1, 8))
        self.assertEqual(parse_target("https://www.hdplay4u.tv/series/tt12004706/s-12/ep-105/"), Target("tt12004706", 12, 105))
        self.assertEqual(parse_target("https://hdplay4u.tv/series/tt12004706/s-05/ep-01?x=1#y"), Target("tt12004706", 5, 1))
        with self.assertRaises(HDError): parse_target("https://hdplay4u.tv/series/tt12004706/s-05")
        with self.assertRaises(HDError): parse_target("https://hdplay4u.tv/series/tt12004706/s-05/ep-00")

    def test_padded_template(self):
        self.assertEqual(build_url("https://h/series/{imdb}/s-{season2}/ep-{episode2}", Target("tt12004706", 5, 1)), "https://h/series/tt12004706/s-05/ep-01")

    def test_frame_blocked(self):
        o = "https://app.example"
        self.assertTrue(frame_blocked({"X-Frame-Options": "SAMEORIGIN"}, o))
        self.assertTrue(frame_blocked({"Content-Security-Policy": "default-src 'self'; frame-ancestors 'self'"}, o))
        self.assertTrue(frame_blocked({"content-security-policy": "frame-ancestors https://other.example"}, o))
        self.assertEqual(frame_blocked({"content-security-policy": "frame-ancestors https://app.example"}, o), "")
        self.assertEqual(frame_blocked({"content-security-policy": "frame-ancestors *"}, o), "")
        self.assertEqual(frame_blocked({"content-security-policy": "frame-ancestors https://*.example"}, o), "")
        self.assertEqual(frame_blocked({}, o), "")

    def test_meta(self):
        html = '<head><meta property="og:title" content="Panchayat S05E01: Ghaayal Sher — HDPlay4u"><meta content="https://image.tmdb.org/a.jpg" property="og:image"></head>'
        self.assertEqual(parse_meta(html), {"title": "Panchayat S05E01: Ghaayal Sher", "thumbnail": "https://image.tmdb.org/a.jpg"})

    def test_template(self):
        self.assertEqual(build_url("https://e/tv/{imdb}/{season}/{episode}", Target("tt1234567", 1, 2)), "https://e/tv/tt1234567/1/2")
        self.assertEqual(build_url("https://e/m/{imdb}", Target("tt1234567")), "https://e/m/tt1234567")


class Api(unittest.TestCase):
    def test_hls_preferred(self):
        r = parse_api({"result": {"title": "T", "hls": "https://c/a.m3u8", "sources": [{"url": "https://c/a.mp4", "quality": "720p"}]}})
        self.assertEqual((r["kind"], r["stream"], r["title"]), ("hls", "https://c/a.m3u8", "T"))

    def test_mp4_best_quality(self):
        raw = {"sources": [{"url": "https://c/a.mp4", "quality": "480p"}, {"url": "https://c/b.mp4", "label": "1080p"}]}
        self.assertEqual(parse_api(raw)["stream"], "https://c/b.mp4")
        self.assertEqual(parse_api({"hls": "https://c/x.m3u8", **raw}, "mp4")["kind"], "native")

    def test_none_and_errors(self):
        with self.assertRaises(HDError) as c: parse_api({"sources": []})
        self.assertEqual(c.exception.code, "unsupported")
        with self.assertRaises(HDError) as c: parse_api({"success": False, "message": "Episode not found"})
        self.assertEqual(c.exception.code, "expired")
        with self.assertRaises(HDError): parse_api({"hls": "javascript:alert(1)"})


if __name__ == "__main__":
    unittest.main()
