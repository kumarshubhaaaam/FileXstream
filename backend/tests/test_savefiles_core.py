import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from app.savefiles_core import (SFError, check_eligibility, extract_code, mask_key, parse_delivery, parse_envelope,
                                parse_file_info, pick_stream, redact)

FIELDS = {"title": "file_title", "thumb": "player_img", "duration": "file_length"}


def info_payload(**over):
    item = {"status": 200, "file_code": "ABCD1234", "file_title": "Sample Video", "file_length": "120",
            "player_img": "https://example.com/t.jpg", "canplay": 1, "file_public": "1",
            "file_premium_only": "0", "file_adult": "0"}
    item.update(over)
    return {"msg": "OK", "status": 200, "result": [item]}


class Links(unittest.TestCase):
    def test_codes(self):
        for u in ("https://savefiles.com/ABCD1234", "https://savefiles.com/d/ABCD1234", "https://www.savefiles.com/embed-ABCD1234.html",
                  "https://savefiles.com/e/ABCD1234", "ABCD1234", "savefiles.com/ABCD1234.html"):
            self.assertEqual(extract_code(u), "ABCD1234", u)

    def test_invalid(self):
        for u in ("", "https://savefiles.com/", "https://savefiles.com/a$b", "https://savefiles.com/ab"):
            with self.assertRaises(SFError): extract_code(u)


class Info(unittest.TestCase):
    def test_parse_and_normalise(self):
        i = parse_file_info(info_payload(), FIELDS, "ABCD1234")
        self.assertEqual((i["title"], i["duration"], i["canplay"], i["public"], i["adult"]), ("Sample Video", 120.0, True, True, False))
        check_eligibility(i)

    def test_envelope_errors(self):
        cases = [({"status": 403, "msg": "Invalid key"}, "invalid_key"), ({"status": 429, "msg": "x"}, "rate_limited"),
                 ({"status": 404, "msg": "x"}, "expired"), ({"status": 500, "msg": "x"}, "unreachable"),
                 ([], "malformed"), ({"status": 200}, "malformed"), ({"status": 200, "result": []}, "expired")]
        for payload, code in cases:
            with self.assertRaises(SFError) as cm:
                parse_file_info(payload, FIELDS)
            self.assertEqual(cm.exception.code, code, payload)

    def test_item_status(self):
        with self.assertRaises(SFError) as cm:
            parse_file_info(info_payload(status=404), FIELDS)
        self.assertEqual(cm.exception.code, "expired")

    def test_code_mismatch(self):
        with self.assertRaises(SFError): parse_file_info(info_payload(file_code="OTHER"), FIELDS, "ABCD1234")

    def test_eligibility_rules(self):
        def code(**o):
            try: check_eligibility(parse_file_info(info_payload(**o), FIELDS)); return "ok"
            except SFError as e: return e.code
        self.assertEqual(code(file_adult="1"), "prohibited")
        self.assertEqual(code(file_adult=None), "unverified")
        self.assertEqual(code(file_public=None), "unverified")
        self.assertEqual(code(file_public="0"), "forbidden")
        self.assertEqual(code(file_premium_only="1"), "forbidden")
        self.assertEqual(code(canplay=0), "encoding")
        self.assertEqual(code(canplay=None), "unavailable")

    def test_moderation_settings(self):
        i = parse_file_info(info_payload(), FIELDS)
        with self.assertRaises(SFError): check_eligibility(i, {"max_duration_s": 60})
        with self.assertRaises(SFError): check_eligibility(i, {"blocked_words": ["sample"]})
        check_eligibility(parse_file_info(info_payload(file_public="0"), FIELDS), {"require_public": False})
        # adult content is rejected no matter what the settings say
        with self.assertRaises(SFError): check_eligibility(parse_file_info(info_payload(file_adult="1"), FIELDS), {"require_public": False, "block_premium_only": False})


class Delivery(unittest.TestCase):
    def payload(self, **res):
        r = {"file_length": "120", "player_img": "https://x/t.jpg",
             "versions": [{"name": "l", "size": "100", "url": "https://c/l.mp4"}, {"name": "h", "size": "300", "url": "https://c/h.mp4"}]}
        r.update(res)
        return {"msg": "OK", "status": 200, "result": r}

    def test_best_mp4(self):
        d = parse_delivery(self.payload())
        self.assertEqual(pick_stream(d), ("https://c/h.mp4", "native"))
        self.assertEqual(d["duration"], 120.0)

    def test_hls_preferred(self):
        d = parse_delivery(self.payload(hls_direct="https://c/master.m3u8"))
        self.assertEqual(pick_stream(d), ("https://c/master.m3u8", "hls"))

    def test_numeric_names(self):
        d = parse_delivery(self.payload(versions=[{"name": "480p", "size": 1, "url": "https://c/a.mp4"}, {"name": "1080p", "size": 1, "url": "https://c/b.mp4"}]))
        self.assertEqual(pick_stream(d)[0], "https://c/b.mp4")

    def test_list_result(self):
        p = self.payload(); p["result"] = [p["result"]]
        self.assertEqual(pick_stream(parse_delivery(p))[1], "native")

    def test_malformed_and_empty(self):
        for p in ({"status": 200, "result": {"versions": "x"}}, {"status": 200, "result": {"versions": []}}, {"status": 200, "result": {}}):
            with self.assertRaises(SFError): parse_delivery(p)


class Secrets(unittest.TestCase):
    def test_redact(self):
        s = redact("GET https://savefiles.com/api/file/info?file_code=A&key=SECRETKEY123 failed; Bearer abc.def", "SECRETKEY123")
        self.assertNotIn("SECRETKEY123", s); self.assertNotIn("abc.def", s)
        self.assertNotIn("SECRET", redact("token=SECRETKEY123"))

    def test_mask(self):
        self.assertEqual(mask_key(""), "")
        self.assertEqual(mask_key("abcdefghijklmnop"), "•" * 8 + "mnop")
        self.assertNotIn("abc", mask_key("abc"))


if __name__ == "__main__":
    unittest.main()
