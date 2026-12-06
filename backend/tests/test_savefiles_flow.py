"""Flow test with network and MongoDB faked (real SSRF client / Motor are not importable offline)."""
import asyncio, json, os, sys, types, unittest
from urllib.parse import parse_qs, urlsplit

os.environ["SECRET_KEY"] = "unit-test-secret-key-123456"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
KEY = "SUPERSECRETAPIKEY9999"


class UnsafeURL(Exception): pass
class Timeout(Exception): pass


class Coll:
    def __init__(self): self.docs = {}
    async def find_one(self, q):
        d = self.docs.get(q["_id"]); return dict(d) if d else None
    async def update_one(self, q, ops, upsert=False):
        doc = self.docs.get(q["_id"]) or ({"_id": q["_id"]} if upsert else None)
        if doc is None: return
        doc.update(ops.get("$set", {}))
        for k in ops.get("$unset", {}): doc.pop(k, None)
        self.docs[q["_id"]] = doc


class DB:
    def __init__(self): self.integrations = Coll()


DBI = DB()
sys.modules["httpx"] = types.SimpleNamespace(TimeoutException=Timeout)
sys.modules["app.db"] = types.SimpleNamespace(get_db=lambda: DBI)
MODE = {}


async def safe_request(method, url, headers=None, timeout=None, read_limit=0):
    if MODE.get("raise"): raise MODE["raise"]
    assert parse_qs(urlsplit(url).query).get("key") == [KEY]
    path = urlsplit(url).path
    body = MODE["account"] if path.endswith("/account/info") else MODE["info"] if path.endswith("/file/info") else MODE["play"]
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return types.SimpleNamespace(status_code=MODE.get("http", 200)), raw, url


async def validate_url(u):
    if "10.0.0.1" in u: raise UnsafeURL("no")
    return u, "h", ["1.1.1.1"]


sys.modules["app.ssrf"] = types.SimpleNamespace(UnsafeURL=UnsafeURL, safe_request=safe_request, validate_url=validate_url)
from app import savefiles  # noqa: E402
from app.providers import ResolveError, resolve  # noqa: E402

ITEM = {"status": 200, "file_code": "ABCD1234", "file_title": "Sample", "file_length": "120", "player_img": "https://e/t.jpg", "canplay": 1}
PLAY = {"status": 200, "result": {"file_length": "120", "hls_direct": "https://c/m.m3u8", "versions": [{"name": "h", "size": "9", "url": "https://c/h.mp4"}]}}
LINK = "https://savefiles.com/ABCD1234"
run = asyncio.run


def reset(save_key=True):
    DBI.__init__(); savefiles._cache = None; savefiles._pb_cache.clear()
    MODE.clear(); MODE.update(account={"status": 200, "msg": "OK", "result": {}}, info={"status": 200, "result": [dict(ITEM)]}, play=json.loads(json.dumps(PLAY)))
    if save_key: run(savefiles.save_key(KEY, False))


def code_of(link=LINK):
    try: run(resolve(link, {})); return "ok"
    except ResolveError as e: return e.code


class Flow(unittest.TestCase):
    def test_key_encrypted_and_masked(self):
        reset()
        self.assertNotIn(KEY, json.dumps(DBI.integrations.docs)); pub = run(savefiles.public_config())
        self.assertNotIn(KEY, json.dumps(pub)); self.assertTrue(pub["api_key_masked"].endswith("9999"))
        run(savefiles.save_key(None, True)); self.assertEqual(run(savefiles.public_config())["api_key_masked"], "")

    def test_any_link_plays_no_approval(self):
        reset(); pb = run(resolve(LINK, {}))
        self.assertEqual((pb.provider, pb.kind, pb.src, pb.title), ("savefiles", "hls", "https://c/m.m3u8", "Sample"))
        MODE["play"]["result"]["hls_direct"] = None
        savefiles._pb_cache.clear()
        pb = run(resolve("https://savefiles.com/d/ABCD1234", {})); self.assertEqual((pb.kind, pb.src), ("native", "https://c/h.mp4"))

    def test_second_open_uses_cache(self):
        reset(); run(resolve(LINK, {})); MODE["raise"] = Timeout()
        self.assertEqual(run(resolve(LINK, {})).src, "https://c/m.m3u8")

    def test_not_configured(self):
        reset(save_key=False); self.assertEqual(code_of(), "unconfigured")

    def test_connection_test(self):
        reset(); self.assertTrue(run(savefiles.test_connection())["ok"])
        MODE["http"] = 403; MODE["account"] = b"{}"
        r = run(savefiles.test_connection()); self.assertFalse(r["ok"])
        self.assertEqual(run(savefiles.public_config())["status"]["state"], "error")

    def test_errors(self):
        reset()
        MODE["raise"] = Timeout(); self.assertEqual(code_of(), "timeout")
        MODE["raise"] = RuntimeError(f"x key={KEY}"); self.assertEqual(code_of(), "unreachable")
        st = run(savefiles.public_config())["status"]["message"]; self.assertNotIn(KEY, st); self.assertIn("RuntimeError", st)
        MODE["raise"] = None; MODE["http"] = 429; self.assertEqual(code_of(), "rate_limited")
        MODE["http"] = 200; MODE["info"] = b"<html>x</html>"; self.assertEqual(code_of(), "malformed")
        MODE["info"] = {"status": 404, "msg": "x"}; self.assertEqual(code_of(), "expired")
        MODE["info"] = {"status": 200, "result": [{**ITEM, "canplay": 0}]}; self.assertEqual(code_of(), "encoding")
        MODE["info"] = {"status": 403, "msg": "Invalid key"}; self.assertEqual(code_of(), "invalid_key")

    def test_unsafe_stream_and_bad_link(self):
        reset(); MODE["play"] = {"status": 200, "result": {"versions": [{"name": "h", "size": 1, "url": "http://10.0.0.1/x.mp4"}]}}
        self.assertEqual(code_of(), "blocked"); self.assertEqual(code_of("https://savefiles.com/a$"), "invalid_code")


if __name__ == "__main__":
    unittest.main()
