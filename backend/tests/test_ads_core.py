import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import ads_core as a  # noqa: E402


class T(unittest.TestCase):
    def test_normalize_ok(self):
        c = a.normalize({"enabled": True, "zone_id": " 1234567 ", "format": "pop", "videos_per_ad": "5", "strict": 1, "timeout_s": 30})
        self.assertEqual((c["zone_id"], c["format"], c["videos_per_ad"], c["strict"], c["enabled"]), ("1234567", "pop", 5, True, True))
        self.assertEqual(a.normalize({})["videos_per_ad"], 3)

    def test_bad_inputs(self):
        for bad in ({"enabled": True, "zone_id": ""}, {"zone_id": "abc"}, {"zone_id": "123"}, {"zone_id": "1234567", "format": "x"},
                    {"zone_id": "1234567", "videos_per_ad": 0}, {"zone_id": "1234567", "videos_per_ad": "x"}, {"zone_id": "1234567", "timeout_s": 5},
                    {"zone_id": "1234567", "videos_per_ad": 999}):
            with self.assertRaises(a.AdsError, msg=str(bad)):
                a.normalize(bad)

    def test_public_view(self):
        self.assertIsNone(a.public_view({}))
        self.assertIsNone(a.public_view({"ads": {"enabled": True, "zone_id": ""}}))
        self.assertIsNone(a.public_view({"ads": {"enabled": False, "zone_id": "1234567"}}))
        v = a.public_view({"ads": a.normalize({"enabled": True, "zone_id": "1234567"})})
        self.assertEqual(v["zone_id"], "1234567"); self.assertNotIn("enabled", v)

    def test_summarize(self):
        s = a.summarize([{"completed": 3, "failed": 1, "requested": 4}, {"skipped": 2}])
        self.assertEqual((s["completed"], s["failed"], s["skipped"], s["completion_rate"]), (3, 1, 2, 75.0))
        self.assertIsNone(a.summarize([])["completion_rate"])

    def test_public_view_has_videos_per_ad(self):
        v = a.public_view({"ads": a.normalize({"enabled": True, "zone_id": "1234567", "videos_per_ad": 4})})
        self.assertEqual(v["videos_per_ad"], 4); self.assertNotIn("strict", v)

    def test_claim_decision(self):
        d = a.claim_decision
        ok = {"tg_id": 1, "ts": 100.0}
        self.assertEqual(d(ok, 1, False, 120), "grant")
        self.assertEqual(d(None, 1, False, 120), "invalid")
        self.assertEqual(d(ok, 2, False, 120), "invalid")          # someone else's ymid
        self.assertEqual(d(ok, 1, False, 101), "too_fast")
        self.assertEqual(d({**ok, "claimed": 1.0}, 1, False, 120), "claimed")
        self.assertEqual(d(ok, 1, True, 120), "pending")           # strict, no postback yet
        self.assertEqual(d({**ok, "pb_impression_reward": "not_valued"}, 1, True, 120), "pending")
        self.assertEqual(d({**ok, "pb_impression_reward": "valued"}, 1, True, 120), "grant")

    def test_summarize_postback(self):
        s = a.summarize([{"pb_impressions": 4, "pb_valued": 3, "pb_not_valued": 1, "pb_clicks": 1, "pb_revenue": 0.0123},
                         {"pb_impressions": 1, "pb_valued": 1, "pb_revenue": 0.004}])
        self.assertEqual((s["pb_impressions"], s["pb_valued"], s["valued_rate"], s["pb_revenue"]), (5, 4, 80.0, 0.0163))
        self.assertIsNone(a.summarize([])["valued_rate"])

    def test_parse_postback(self):
        p = a.parse_postback({"ymid": "abcdef0123456789abcd", "event_type": "Impression", "reward_event_type": "valued",
                              "estimated_price": "0.0031", "zone_id": "1234567", "telegram_id": "42", "request_var": "watch"})
        self.assertEqual((p["event_type"], p["reward"], p["price"], p["telegram_id"], p["zone_id"]),
                         ("impression", "valued", 0.0031, 42, "1234567"))
        # unreplaced macros, junk and absurd prices are neutralised
        q = a.parse_postback({"ymid": "{ymid}", "event_type": "boom", "estimated_price": "nan", "telegram_id": "{telegram_id}"})
        self.assertEqual((q["ymid"], q["event_type"], q["price"], q["telegram_id"]), ("", "", 0.0, None))
        self.assertEqual(a.parse_postback({"estimated_price": "1e9"})["price"], 0.0)
        self.assertEqual(a.parse_postback({"ymid": "../../etc"})["ymid"], "")

    def test_key_and_url(self):
        k = a.make_key()
        self.assertTrue(a.key_ok(k, k)); self.assertFalse(a.key_ok(k + "x", k)); self.assertFalse(a.key_ok("", "")); self.assertFalse(a.key_ok("x", ""))
        u = a.postback_url("https://x.example/", k)
        self.assertTrue(u.startswith("https://x.example/api/ads/postback?key=" + k))
        for m in a.PB_MACROS:
            self.assertIn(f"{m}={{{m}}}", u)
        y = a.new_ymid(); self.assertTrue(a.valid_ymid(y)); self.assertNotEqual(y, a.new_ymid())


if __name__ == "__main__":
    unittest.main()
