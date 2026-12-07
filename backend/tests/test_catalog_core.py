"""Pure helpers of Popular Movies & Series: shaping, ratings, curation, links, pagination, progress."""
import os, sys, unittest
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import catalog_core as cc  # noqa: E402

MOVIE = {"id": 603, "title": "The Matrix", "release_date": "1999-03-30", "poster_path": "/abc123.jpg", "backdrop_path": "/bd1234.jpg",
         "vote_average": 8.2, "vote_count": 25000, "overview": "A hacker learns the truth."}
TV = {"id": 1396, "name": "Breaking Bad", "first_air_date": "2008-01-20", "poster_path": "/tv1234.jpg", "vote_average": 8.9, "vote_count": 12000}


class Shaping(unittest.TestCase):
    def test_slim_movie_and_tv(self):
        m = cc.slim("movie", MOVIE)
        self.assertEqual((m["id"], m["title"], m["year"], m["poster"], m["rating"], m["rating_src"]), (603, "The Matrix", 1999, "/abc123.jpg", 8.2, "tmdb"))
        t = cc.slim("tv", TV)
        self.assertEqual((t["title"], t["year"], t["kind"]), ("Breaking Bad", 2008, "tv"))

    def test_slim_rejects_unshowable(self):
        self.assertIsNone(cc.slim("movie", {**MOVIE, "poster_path": None}))
        self.assertIsNone(cc.slim("movie", {**MOVIE, "title": ""}))
        self.assertIsNone(cc.slim("movie", {**MOVIE, "id": 0}))
        self.assertIsNone(cc.slim("other", MOVIE))
        self.assertIsNone(cc.slim("movie", None))

    def test_image_path_cannot_carry_a_url(self):
        self.assertEqual(cc.img_path("https://evil.example/x.jpg"), "")
        self.assertEqual(cc.img_path("/../../x.jpg"), "")
        self.assertEqual(cc.img_path("/abc123.jpg"), "/abc123.jpg")
        self.assertEqual(cc.slim("movie", {**MOVIE, "poster_path": "//evil.example/a.jpg"}), None)

    def test_rating_never_relabels(self):
        self.assertEqual(cc.pick_rating(7.0, 10, 8.4), (8.4, "imdb"))
        self.assertEqual(cc.pick_rating(7.04, 10, None), (7.0, "tmdb"))
        self.assertEqual(cc.pick_rating(0, 0, None), (None, ""))
        self.assertEqual(cc.pick_rating(9.0, 0, None), (None, ""))  # no votes: not a rating
        self.assertEqual(cc.pick_rating(7, 5, 0), (7.0, "tmdb"))

    def test_omdb(self):
        self.assertEqual(cc.parse_omdb({"Response": "True", "imdbRating": "8.7", "imdbVotes": "2,000,123"}), (8.7, 2000123))
        self.assertEqual(cc.parse_omdb({"Response": "True", "imdbRating": "N/A"}), (None, 0))
        self.assertEqual(cc.parse_omdb({"Response": "False", "Error": "x"}), (None, 0))
        self.assertEqual(cc.parse_omdb({"imdbRating": "11"}), (None, 0))
        self.assertEqual(cc.parse_omdb("garbage"), (None, 0))

    def test_cards_are_small(self):
        c = cc.card(cc.slim("movie", MOVIE))
        self.assertEqual(set(c), {"id", "kind", "title", "year", "poster", "rating", "rating_src", "date", "upcoming"})
        self.assertIn("backdrop", cc.featured_card(cc.slim("movie", MOVIE)))

    def test_upcoming_release_date_and_status(self):
        today = date(2026, 12, 7)
        self.assertTrue(cc.movie_upcoming({"kind": "movie", "date": "2026-12-08"}, today))
        self.assertFalse(cc.movie_upcoming({"kind": "movie", "date": "2026-12-07"}, today))
        self.assertTrue(cc.movie_upcoming({"kind": "movie", "status": "Post Production"}, today))
        self.assertFalse(cc.movie_upcoming({"kind": "movie", "date": "bad"}, today))
        self.assertFalse(cc.movie_upcoming({"kind": "tv", "date": "2026-12-08"}, today))

    def test_movie_detail(self):
        d = cc.detail("movie", {**MOVIE, "imdb_id": "tt0133093", "runtime": 136, "genres": [{"name": "Action"}, {"name": "Sci-Fi"}], "tagline": "t", "status": "Released"})
        self.assertEqual((d["imdb_id"], d["runtime"], d["genres"], d["date"]), ("tt0133093", 136, ["Action", "Sci-Fi"], "1999-03-30"))
        self.assertNotIn("seasons", d)
        self.assertEqual(cc.detail("movie", {**MOVIE, "imdb_id": "bad"})["imdb_id"], "")

    def test_tv_detail_seasons(self):
        raw = {**TV, "external_ids": {"imdb_id": "tt0903747"}, "episode_run_time": [47], "number_of_seasons": 2, "number_of_episodes": 20,
               "seasons": [{"season_number": 0, "episode_count": 2, "name": "Specials"}, {"season_number": 2, "episode_count": 13, "air_date": "2009-03-08", "poster_path": "/s2aaaaa.jpg"},
                           {"season_number": 1, "episode_count": 7, "name": "Season 1"}, {"season_number": 3, "episode_count": 0}]}
        d = cc.detail("tv", raw)
        self.assertEqual(d["imdb_id"], "tt0903747")
        self.assertEqual([s["number"] for s in d["seasons"]], [1, 2, 0])  # specials last, empty seasons dropped
        self.assertEqual((d["runtime"], d["season_count"], d["episode_count"]), (47, 2, 20))
        self.assertEqual(d["seasons"][1]["name"], "Season 2")

    def test_episodes(self):
        raw = {"episodes": [{"episode_number": 2, "name": "B", "air_date": "2099-01-01", "runtime": 45, "still_path": "/st12345.jpg"},
                            {"episode_number": 1, "name": "", "air_date": "2008-01-20", "overview": "o"},
                            {"episode_number": 1, "name": "dup"}, {"episode_number": 0}, "junk",
                            {"episode_number": 3, "air_date": "bad"}]}
        eps = cc.episodes(raw, today=date(2026, 1, 1))
        self.assertEqual([e["number"] for e in eps], [1, 2, 3])
        self.assertEqual((eps[0]["name"], eps[0]["aired"]), ("Episode 1", True))
        self.assertEqual((eps[1]["aired"], eps[1]["runtime"], eps[1]["still"]), (False, 45, "/st12345.jpg"))
        self.assertFalse(eps[2]["aired"])


class Links(unittest.TestCase):
    def test_play_url_matches_provider_parser(self):
        from app.hdplay4u_core import parse_target
        u = cc.play_url("hdplay4u.tv", "tv", "tt0903747", 1, 2)
        self.assertEqual(u, "https://hdplay4u.tv/series/tt0903747/s-01/ep-02")
        t = parse_target(u)
        self.assertEqual((t.imdb, t.season, t.episode), ("tt0903747", 1, 2))
        self.assertEqual(cc.play_url("hdplay4u.tv", "tv", "tt0903747", 12, 105), "https://hdplay4u.tv/series/tt0903747/s-12/ep-105")
        m = cc.play_url("hdplay4u.tv", "movie", "tt0133093")
        self.assertEqual(m, "https://hdplay4u.tv/watch/tt0133093")
        self.assertEqual(parse_target(m).imdb, "tt0133093")

    def test_play_url_refuses_bad_input(self):
        self.assertEqual(cc.play_url("hdplay4u.tv", "movie", "bad"), "")
        self.assertEqual(cc.play_url("", "movie", "tt0133093"), "")
        self.assertEqual(cc.play_url("evil.com/x", "movie", "tt0133093"), "")
        self.assertEqual(cc.play_url("hdplay4u.tv", "tv", "tt0133093", None, 1), "")
        self.assertEqual(cc.play_url("hdplay4u.tv", "tv", "tt0133093", 1, 0), "")

    def test_title_link(self):
        self.assertEqual(cc.title_link("tv", 1396), "fx://tv/1396")
        self.assertEqual(cc.parse_title_link("fx://tv/1396"), ("tv", 1396))
        self.assertIsNone(cc.parse_title_link("https://x.com"))
        self.assertIsNone(cc.parse_title_link("fx://movie/abc"))


class Settings(unittest.TestCase):
    def test_defaults_and_clamps(self):
        s = cc.norm_settings(None)
        self.assertEqual((s["movies_count"], s["series_count"], s["update_hours"], s["movies_enabled"]), (50, 50, 24, False))  # movies are off by default, series on
        s = cc.norm_settings({"movies_count": 9999, "series_count": 0, "update_hours": -4, "movies_enabled": False, "series_enabled": 0})
        self.assertEqual((s["movies_count"], s["series_count"], s["update_hours"], s["movies_enabled"], s["series_enabled"]), (100, 1, 1, False, False))

    def test_interleave(self):
        a, b = [{"id": 1}, {"id": 2}, {"id": 3}], [{"id": 9}, {"id": 2}]
        self.assertEqual([i["id"] for i in cc.interleave(a, b)], [1, 9, 2, 3])
        self.assertTrue(cc.norm_settings(None)["series_india"])

    def test_garbage_is_survivable(self):
        s = cc.norm_settings({"order": "x", "excluded": {"movie": "y", "tv": [1, "2", "a", 1, -3, None]}, "featured": [1, {"kind": "x", "id": 1}, {"kind": "tv", "id": "7"}, {"kind": "tv", "id": 7}]})
        self.assertEqual(s["excluded"]["tv"], [1, 2])
        self.assertEqual(s["featured"], [{"kind": "tv", "id": 7}])
        self.assertEqual(s["order"], {"movie": [], "tv": []})

    def test_featured_capped(self):
        s = cc.norm_settings({"featured": [{"kind": "movie", "id": i} for i in range(1, 30)]})
        self.assertEqual(len(s["featured"]), cc.MAX_FEATURED)

    def test_merge_order_exclusion_count(self):
        auto = [{"id": i} for i in range(1, 11)]
        s = cc.norm_settings({"movies_count": 1, "order": {"movie": [9, 1, 2]}, "excluded": {"movie": [2]}})
        self.assertEqual([i["id"] for i in cc.merge_list("movie", auto, [{"id": 1}, {"id": 9}, {"id": 2}], s)], [9, 1])
        self.assertEqual(cc.merge_list("movie", auto, [], cc.norm_settings(None)), [])
        self.assertFalse(cc.norm_settings({"auto_update": True})["auto_update"])

    def test_paginate(self):
        items = list(range(55))
        p = cc.paginate(items, 1, 24)
        self.assertEqual((len(p["items"]), p["pages"], p["total"]), (24, 3, 55))
        self.assertEqual(len(cc.paginate(items, 3, 24)["items"]), 7)
        self.assertEqual(cc.paginate(items, 99, 24)["page"], 3)
        self.assertEqual(cc.paginate([], 1, 24), {"items": [], "page": 1, "pages": 1, "total": 0})
        self.assertEqual(len(cc.paginate(items, 1, 9999)["items"]), 50)


class Progress(unittest.TestCase):
    def test_progress_state(self):
        self.assertEqual(cc.progress_state(None), {"position": 0, "duration": 0, "finished": False, "started": False})
        st = cc.progress_state({"position": 120.46, "duration": 3000, "finished": False})
        self.assertEqual((st["position"], st["started"]), (120.5, True))

    def test_next_episode(self):
        seasons = [{"number": 1, "episodes": 7}, {"number": 2, "episodes": 13}, {"number": 0, "episodes": 2}]
        self.assertEqual(cc.next_episode(seasons, 1, 3), (1, 4))
        self.assertEqual(cc.next_episode(seasons, 1, 7), (2, 1))
        self.assertIsNone(cc.next_episode(seasons, 2, 13))  # specials are never "next"
        self.assertEqual(cc.next_episode([{"number": 1, "episodes": 7}, {"number": 3, "episodes": 5}], 1, 7), (3, 1))  # gaps in numbering

    def test_latest_watched(self):
        parse = lambda u: {"a": (1, 2), "b": (2, 1)}.get(u)  # noqa: E731
        rows = [{"url": "a", "updated_at": 10}, {"url": "b", "updated_at": 20}, {"url": "zzz", "updated_at": 99}]
        w = cc.latest_watched(rows, parse)
        self.assertEqual((w["season"], w["episode"]), (2, 1))
        self.assertIsNone(cc.latest_watched([], parse))


if __name__ == "__main__":
    unittest.main()
