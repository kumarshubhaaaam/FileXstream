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

    # ---------------------------------------------------------------- Tads + rotation + 24 h cap
    def test_normalize_tads(self):
        c = a.normalize({"enabled": True, "tads_enabled": True, "tads_widget_id": " 4321 ", "tads_strict": 1})
        self.assertEqual((c["tads_widget_id"], c["tads_enabled"], c["tads_strict"], c["zone_id"]), ("4321", True, True, ""))
        for bad in ({"tads_enabled": True}, {"tads_enabled": True, "tads_widget_id": "abc"},
                    {"enabled": True, "monetag_enabled": True, "zone_id": ""},                      # nothing configured
                    {"enabled": True, "zone_id": "1234567", "monetag_enabled": False}):               # only network is switched off
            with self.assertRaises(a.AdsError, msg=str(bad)):
                a.normalize(bad)

    def test_active_networks_and_public_view(self):
        doc = lambda **k: {"ads": a.normalize({"enabled": True, **k})}
        self.assertEqual(a.public_view(doc(zone_id="1234567"))["networks"], ["monetag"])
        self.assertEqual(a.public_view(doc(tads_enabled=True, tads_widget_id="77"))["networks"], ["tads"])
        v = a.public_view(doc(zone_id="1234567", tads_enabled=True, tads_widget_id="77"))
        self.assertEqual((v["networks"], v["tads_widget_id"], v["daily_cap"]), (["monetag", "tads"], "77", 5))
        self.assertNotIn("tads_strict", v)
        # Tads on but master switch off -> nothing is served
        self.assertIsNone(a.public_view({"ads": a.normalize({"enabled": False, "tads_enabled": True, "tads_widget_id": "77"})}))

    def test_rotation_alternates(self):
        now = 1_000_000.0
        act = ["monetag", "tads"]
        claims = {"monetag": [], "tads": []}
        order = []
        for i in range(10):
            n = a.pick_network(act, claims, now + i)
            order.append(n)
            claims[n].append(now + i)
        self.assertEqual(order, ["monetag", "tads"] * 5)                      # strict alternation, 5 + 5
        self.assertIsNone(a.pick_network(act, claims, now + 11))              # then nothing until the window moves

    def test_cap_is_five_per_network_per_24h(self):
        now = 2_000_000.0
        act = ["monetag", "tads"]
        claims = {"monetag": [now - 100 * i for i in range(5)], "tads": [now - 50]}
        u = a.usage(claims, now)
        self.assertEqual((u["monetag"]["used"], u["monetag"]["left"], u["tads"]["left"]), (5, 0, 4))
        self.assertEqual(a.pick_network(act, claims, now), "tads")           # monetag is full -> tads even if monetag is next
        self.assertEqual(a.pick_network(act, {**claims, "tads": [now - 10] * 5}, now), None)
        # the slot frees exactly 24 h after the oldest of the five
        self.assertEqual(u["monetag"]["reset_at"], now - 400 + a.WINDOW_S)
        later = now - 400 + a.WINDOW_S + 1
        self.assertEqual(a.usage(claims, later)["monetag"]["left"], 1)       # one Monetag slot is back
        self.assertEqual(a.pick_network(["monetag"], claims, later), "monetag")

    def test_old_ads_leave_the_window(self):
        now = 3_000_000.0
        old = {"monetag": [now - a.WINDOW_S - 1] * 9, "tads": [now - a.WINDOW_S]}   # all older than 24 h
        self.assertEqual(a.usage(old, now)["monetag"]["used"], 0)
        self.assertEqual(a.usage(old, now)["tads"]["used"], 0)
        self.assertIsNone(a.last_network(old, now))
        self.assertEqual(a.pick_network(["monetag", "tads"], old, now), "monetag")

    def test_skip_falls_back_and_single_network(self):
        now = 4_000_000.0
        self.assertEqual(a.pick_network(["monetag", "tads"], {}, now, skip=("monetag",)), "tads")
        self.assertIsNone(a.pick_network(["monetag"], {}, now, skip=("monetag",)))
        self.assertEqual(a.pick_network(["tads"], {"monetag": [now - 1] * 3}, now), "tads")   # inactive network is ignored

    def test_status(self):
        now = 5_000_000.0
        st = a.status(["monetag", "tads"], {"monetag": [now - 10] * 5, "tads": [now - 20] * 5}, now)
        self.assertEqual((st["left"], st["cap"]), (0, 10))
        self.assertEqual(st["reset_at"], now - 20 + a.WINDOW_S)               # soonest slot to open
        st = a.status(["monetag", "tads"], {"monetag": [now - 10] * 5}, now)
        self.assertEqual((st["left"], st["reset_at"]), (5, None))
        self.assertEqual(a.status(["tads"], {}, now)["cap"], 5)

    def test_strict_for_and_parse_tads(self):
        cfg = a.current({"ads": {"strict": True, "tads_strict": False}})
        self.assertTrue(a.strict_for(cfg, "monetag")); self.assertFalse(a.strict_for(cfg, "tads"))
        p = a.parse_tads({"telegram_id": 42, "widget_id": "123"})
        self.assertEqual((p["telegram_id"], p["widget_id"]), (42, "123"))
        self.assertIsNone(a.parse_tads({"telegram_id": "{telegram_id}"})["telegram_id"])
        self.assertTrue(a.tads_postback_url("https://x.io/", "K").endswith("/api/ads/tads-postback?key=K"))

    def test_summarize_tads(self):
        s = a.summarize([{"tads_completed": 3, "tads_failed": 1, "tads_wh_views": 4, "tads_wh_matched": 3, "tads_wh_unmatched": 1}])
        self.assertEqual((s["tads_completion_rate"], s["tads_wh_matched"], s["tads_wh_unmatched"]), (75.0, 3, 1))
        self.assertIsNone(a.summarize([])["tads_completion_rate"])


if __name__ == "__main__":
    unittest.main()
