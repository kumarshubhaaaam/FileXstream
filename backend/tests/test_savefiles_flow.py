"""End-to-end flow of the SaveFiles integration with the network and MongoDB replaced by fakes.

The real SSRF client and Motor are not importable offline, so they are stubbed; everything in
app/savefiles.py, app/savefiles_core.py and the resolver glue in app/providers.py is the real code.
"""
import asyncio, json, os, sys, types, unittest
from urllib.parse import parse_qs, urlsplit

os.environ["SECRET_KEY"] = "unit-test-secret-key-123456"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

KEY = "SUPERSECRETAPIKEY9999"


class UnsafeURL(Exception): pass
class Timeout(Exception): pass


class Coll:
    def __init__(self): self.docs = {}; self.n = 0
    async def find_one(self, q):
        for d in self.docs.values():
            if all(d.get(k) == v for k, v in q.items()): return dict(d)
    async def update_one(self, q, ops, upsert=False):
        doc = await self.find_one(q)
        if doc is None:
            if not upsert: return
            doc = dict(q); doc.update(ops.get("$setOnInsert", {}))
        doc.update(ops.get("$set", {}))
        for k in ops.get("$unset", {}): doc.pop(k, None)
        self.docs[doc["_id"]] = doc
    async def insert_one(self, d): self.n += 1; self.docs[self.n] = {**d, "_id": self.n}
    async def delete_one(self, q): self.docs.pop(q["_id"], None)
    def find(self, q=None): return Cursor([dict(d) for d in self.docs.values()])


class Cursor:
    def __init__(self, rows): self.rows = rows
    def sort(self, f, d=1): self.rows.sort(key=lambda r: r.get(f, 0), reverse=d == -1); return self
    async def to_list(self, n): return self.rows[:n]


class DB:
    def __init__(self): self.integrations, self.integration_logs, self.savefiles_videos = Coll(), Coll(), Coll()


DBI = DB()
sys.modules["httpx"] = types.SimpleNamespace(TimeoutException=Timeout, AsyncClient=None, Response=object)
sys.modules["app.db"] = types.SimpleNamespace(get_db=lambda: DBI, ensure_indexes=None)
CALLS = []
MODE = {"info": None, "play": None, "http": 200, "raise": None}


async def safe_request(method, url, headers=None, timeout=None, read_limit=0):
    CALLS.append(url)
    if MODE["raise"]: raise MODE["raise"]
    path = urlsplit(url).path
    assert parse_qs(urlsplit(url).query).get("key") == [KEY], "key must be sent as query param"
    if path.endswith("/account/info"): body = {"msg": "OK", "status": 200, "result": {"email": "a@b.c"}}
    elif path.endswith("/file/info"): body = MODE["info"]
    elif path.endswith("/file/direct_link"): body = MODE["play"]
    else: raise AssertionError(path)
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    return types.SimpleNamespace(status_code=MODE["http"]), raw, url


async def validate_url(u):
    if "10.0.0.1" in u: raise UnsafeURL("This address is not allowed")
    return u, "h", ["1.1.1.1"]


sys.modules["app.ssrf"] = types.SimpleNamespace(UnsafeURL=UnsafeURL, safe_request=safe_request, validate_url=validate_url)

from app import savefiles  # noqa: E402
from app.providers import ResolveError, resolve  # noqa: E402

ITEM = {"status": 200, "file_code": "ABCD1234", "file_title": "Sample Video", "file_length": "120", "player_img": "https://e/t.jpg",
        "canplay": 1, "file_public": "1", "file_premium_only": "0", "file_adult": "0"}
PLAY = {"msg": "OK", "status": 200, "result": {"file_length": "120", "player_img": "https://e/p.jpg", "hls_direct": "https://c/m.m3u8",
        "versions": [{"name": "h", "size": "9", "url": "https://c/h.mp4"}]}}
LINK = "https://savefiles.com/ABCD1234"
run = asyncio.run


def reset(**item):
    DBI.__init__(); CALLS.clear(); savefiles._cfg_cache = None; savefiles._info_cache.clear()
    MODE.update(info={"msg": "OK", "status": 200, "result": [{**ITEM, **item}]}, play=PLAY, http=200, raise_=None)
    MODE["raise"] = None
    run(savefiles.save_config({"enabled": True, "mode": "api"}, new_key=KEY))


def code_of(link=LINK):
    try: run(resolve(link, {})); return "ok"
    except ResolveError as e: return e.code


class Flow(unittest.TestCase):
    def test_key_encrypted_masked_and_never_public(self):
        reset()
        raw = DBI.integrations.docs["savefiles"]
        self.assertNotIn(KEY, json.dumps(raw)); self.assertIn("api_key_enc", raw)
        pub = savefiles.public_config(run(savefiles.load_config(fresh=True)))
        self.assertNotIn(KEY, json.dumps(pub)); self.assertTrue(pub["api_key_masked"].endswith("9999")); self.assertTrue(pub["configured"])

    def test_unconfigured_message(self):
        reset(); run(savefiles.save_config({"enabled": False}))
        self.assertEqual(code_of(), "unconfigured")

    def test_test_connection(self):
        reset(); self.assertTrue(run(savefiles.test_connection())["ok"])
        self.assertEqual(run(savefiles.load_config(fresh=True))["status"]["state"], "ok")
        MODE["info"] = None
        MODE["http"] = 403
        r = run(savefiles.test_connection()); self.assertFalse(r["ok"]); self.assertEqual(r["code"], "invalid_key")

    def test_must_be_approved(self):
        reset(); self.assertEqual(code_of(), "unapproved")
        v = run(savefiles.add_video(LINK)); self.assertEqual(v["status"], "pending")
        self.assertEqual(code_of(), "unapproved")
        run(savefiles.set_approval("ABCD1234", True))
        pb = run(resolve(LINK, {}))
        self.assertEqual((pb.provider, pb.kind, pb.src, pb.title), ("savefiles", "hls", "https://c/m.m3u8", "Sample Video"))
        MODE["play"] = {**PLAY, "result": {**PLAY["result"], "hls_direct": None}}
        pb = run(resolve(LINK, {})); self.assertEqual((pb.kind, pb.src), ("native", "https://c/h.mp4"))
        run(savefiles.set_approval("ABCD1234", False)); self.assertEqual(code_of(), "unapproved")

    def test_adult_rejected_everywhere(self):
        reset(file_adult="1")
        v = run(savefiles.add_video(LINK)); self.assertEqual(v["status"], "rejected")
        with self.assertRaises(savefiles.SFError): run(savefiles.set_approval("ABCD1234", True))
        # approved earlier, later flagged adult by provider -> blocked at playback and demoted
        reset(); run(savefiles.add_video(LINK)); run(savefiles.set_approval("ABCD1234", True)); self.assertEqual(code_of(), "ok")
        savefiles._info_cache.clear(); MODE["info"]["result"][0]["file_adult"] = "1"
        self.assertEqual(code_of(), "prohibited")
        self.assertEqual(DBI.savefiles_videos.docs["ABCD1234"]["status"], "rejected")

    def test_states(self):
        for item, expect in (({"canplay": 0}, "encoding"), ({"file_public": "0"}, "forbidden"), ({"file_adult": None}, "unverified"), ({"status": 404}, "expired")):
            reset(); run(savefiles.add_video(LINK)) if not item.get("status") else None
            DBI.savefiles_videos.docs["ABCD1234"] = {"_id": "ABCD1234", "status": "approved", "title": "t"}
            savefiles._info_cache.clear(); MODE["info"]["result"][0].update(item)
            self.assertEqual(code_of(), expect, item)

    def test_failures(self):
        reset(); run(savefiles.add_video(LINK)); run(savefiles.set_approval("ABCD1234", True)); savefiles._info_cache.clear()
        MODE["raise"] = Timeout(); self.assertEqual(code_of(), "timeout")
        MODE["raise"] = UnsafeURL("x"); self.assertEqual(code_of(), "blocked")
        MODE["raise"] = RuntimeError("boom"); self.assertEqual(code_of(), "unreachable")
        MODE["raise"] = None; MODE["http"] = 429; self.assertEqual(code_of(), "rate_limited")
        MODE["http"] = 200; MODE["info"] = b"<html>not json</html>"; self.assertEqual(code_of(), "malformed")
        MODE["info"] = {"msg": "OK", "status": 200, "result": [{**ITEM}]}; savefiles._info_cache.clear()
        MODE["play"] = {"status": 200, "result": {"versions": "bad"}}; self.assertEqual(code_of(), "malformed")

    def test_unsafe_stream_rejected(self):
        reset(); run(savefiles.add_video(LINK)); run(savefiles.set_approval("ABCD1234", True))
        MODE["play"] = {"status": 200, "result": {"versions": [{"name": "h", "size": 1, "url": "http://10.0.0.1/x.mp4"}]}}
        self.assertEqual(code_of(), "blocked")

    def test_logs_redacted(self):
        reset(); MODE["raise"] = RuntimeError(f"fail https://x/?key={KEY}")
        run(savefiles.test_connection())
        logs = run(savefiles.list_logs())
        self.assertTrue(logs); self.assertNotIn(KEY, json.dumps(logs))
        MODE["raise"] = None; run(savefiles.test_connection())
        self.assertIsNotNone(run(savefiles.load_config(fresh=True))["last_success"])

    def test_auto_falls_back_to_embed_but_only_when_approved(self):
        reset(); run(savefiles.save_config({"mode": "auto"}))
        run(savefiles.add_video(LINK)); run(savefiles.set_approval("ABCD1234", True))
        MODE["raise"] = Timeout()
        pb = run(resolve(LINK, {}))
        self.assertEqual((pb.kind, pb.src), ("embed", "https://streamhls.to/e/ABCD1234"))
        run(savefiles.set_approval("ABCD1234", False)); self.assertEqual(code_of(), "unapproved")

    def test_auto_unverified_add_and_approve_when_api_down(self):
        reset(); run(savefiles.save_config({"mode": "auto"})); MODE["raise"] = Timeout()
        v = run(savefiles.add_video(LINK, "My clip")); self.assertEqual((v["status"], v["verified"], v["title"]), ("pending", False, "My clip"))
        self.assertEqual(code_of(), "unapproved")
        self.assertEqual(run(savefiles.set_approval("ABCD1234", True))["verified"], False)
        self.assertEqual(run(resolve(LINK, {})).kind, "embed")

    def test_auto_never_falls_back_on_content_problems(self):
        reset(file_adult="1"); run(savefiles.save_config({"mode": "auto"}))
        run(savefiles.add_video(LINK)); DBI.savefiles_videos.docs["ABCD1234"]["status"] = "approved"
        self.assertEqual(code_of(), "prohibited")
        reset(); run(savefiles.save_config({"mode": "auto"})); run(savefiles.add_video(LINK)); run(savefiles.set_approval("ABCD1234", True))
        savefiles._info_cache.clear(); MODE["info"]["result"][0]["canplay"] = 0
        self.assertEqual(code_of(), "encoding")
        MODE["info"] = {"status": 404, "msg": "x"}; savefiles._info_cache.clear()
        self.assertEqual(code_of(), "expired")

    def test_embed_mode_needs_no_key_and_still_needs_approval(self):
        reset(); run(savefiles.save_config({"mode": "embed"}, clear_key=True)); CALLS.clear()
        self.assertEqual(code_of(), "unapproved")
        run(savefiles.add_video(LINK, "Clip")); run(savefiles.set_approval("ABCD1234", True))
        self.assertEqual(run(resolve(LINK, {})).src, "https://streamhls.to/e/ABCD1234"); self.assertEqual(CALLS, [])

    def test_embed_host_allowlist(self):
        reset(); run(savefiles.save_config({"mode": "embed", "embed_template": "https://evil.example/e/{code}"}))
        run(savefiles.add_video(LINK)); run(savefiles.set_approval("ABCD1234", True))
        self.assertEqual(code_of(), "blocked")

    def test_pasted_embed_link_is_treated_as_savefiles(self):
        reset(); run(savefiles.save_config({"mode": "embed"}))
        EMB = "https://streamhls.to/e/ABCD1234"
        self.assertEqual(code_of(EMB), "unapproved")
        run(savefiles.add_video(EMB, "Clip")); run(savefiles.set_approval("ABCD1234", True))
        self.assertEqual(run(resolve(EMB, {})).src, EMB)
        self.assertEqual(run(resolve(LINK, {})).src, EMB)  # same video via the savefiles link

    def test_approval_off_still_runs_content_checks(self):
        reset(); run(savefiles.save_config({"moderation": {"require_approval": False}}))
        self.assertEqual(code_of(), "ok")  # never added, never approved
        savefiles._info_cache.clear(); MODE["info"]["result"][0]["file_adult"] = "1"
        self.assertEqual(code_of(), "prohibited")
        savefiles._info_cache.clear(); MODE["info"]["result"][0].update(file_adult="0", file_public="0")
        self.assertEqual(code_of(), "forbidden")

    def test_approval_off_unverified_needs_allow_unverified(self):
        reset(); run(savefiles.save_config({"mode": "auto", "moderation": {"require_approval": False}})); MODE["raise"] = Timeout()
        self.assertEqual(code_of(), "unverified")
        run(savefiles.save_config({"moderation": {"require_approval": False, "allow_unverified": True}}))
        self.assertEqual(run(resolve(LINK, {})).kind, "embed")
        run(savefiles.save_config({"mode": "embed"}))
        self.assertEqual(run(resolve("https://streamhls.to/e/ABCD1234", {})).kind, "embed")

    def test_approval_off_respects_admin_rejection(self):
        reset(file_adult="1"); run(savefiles.add_video(LINK))  # stored as rejected
        run(savefiles.save_config({"moderation": {"require_approval": False}}))
        self.assertEqual(code_of(), "prohibited")

    def test_invalid_link(self):
        reset(); self.assertEqual(code_of("https://savefiles.com/a$"), "invalid_code")


if __name__ == "__main__":
    unittest.main()
