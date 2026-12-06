import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app import ads_core as a  # noqa: E402


class T(unittest.TestCase):
    def test_normalize_ok(self):
        c = a.normalize({"enabled": True, "zone_id": " 1234567 ", "format": "pop", "every_n": "3", "cooldown_s": 60, "timeout_s": 30})
        self.assertEqual((c["zone_id"], c["format"], c["every_n"], c["cooldown_s"], c["enabled"]), ("1234567", "pop", 3, 60, True))

    def test_bad_inputs(self):
        for bad in ({"enabled": True, "zone_id": ""}, {"zone_id": "abc"}, {"zone_id": "123"}, {"zone_id": "1234567", "format": "x"},
                    {"zone_id": "1234567", "every_n": 0}, {"zone_id": "1234567", "every_n": "x"}, {"zone_id": "1234567", "timeout_s": 5},
                    {"zone_id": "1234567", "cooldown_s": 99999}):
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


if __name__ == "__main__":
    unittest.main()
