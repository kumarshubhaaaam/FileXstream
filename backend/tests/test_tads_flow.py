"""Tads webhook + claim/rotation/cap flow with MongoDB faked (no FastAPI needed)."""
import asyncio, os, sys, time, types, unittest

os.environ["SECRET_KEY"] = "unit-test-secret-key-123456"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
KEY = "t" * 32


def _match(doc, q):
    for k, v in q.items():
        if isinstance(v, dict):
            for op, x in v.items():
                have = k in doc
                if op == "$exists" and have != x: return False
                if op == "$gte" and not (have and doc[k] >= x): return False
                if op == "$ne" and doc.get(k) == x: return False
        elif doc.get(k) != v:
            return False
    return True


class Res:
    def __init__(self, n): self.modified_count = n


class Cur:
    def __init__(self, rows): self.rows = rows
    async def to_list(self, n): return self.rows[:n]


class Coll:
    def __init__(self): self.docs = {}
    async def insert_one(self, d): self.docs[d["_id"]] = dict(d)
    async def find_one(self, q):
        for d in self.docs.values():
            if _match(d, q): return dict(d)
    def find(self, q, proj=None): return Cur([dict(d) for d in self.docs.values() if _match(d, q)])
    async def update_one(self, q, ops, upsert=False):
        hit = next((d for d in self.docs.values() if _match(d, q)), None)
        if hit is None:
            if not upsert: return Res(0)
            hit = self.docs.setdefault(q["_id"], {"_id": q["_id"]})
        hit.update(ops.get("$set", {}))
        for k, v in ops.get("$inc", {}).items(): hit[k] = hit.get(k, 0) + v
        return Res(1)
    async def find_one_and_update(self, q, ops, sort=None, return_document=False):
        rows = [d for d in self.docs.values() if _match(d, q)]
        if sort: rows.sort(key=lambda d: d.get(sort[0][0], 0), reverse=sort[0][1] < 0)
        if not rows: return None
        d = rows[0]; d.update(ops.get("$set", {}))
        for k, v in ops.get("$inc", {}).items(): d[k] = d.get(k, 0) + v
        return dict(d)


class DB:
    def __init__(self): self.ad_sessions = Coll(); self.ad_stats = Coll(); self.users = Coll()


DBI = DB()
CFG = {}
sys.modules["app.db"] = types.SimpleNamespace(get_db=lambda: DBI)


async def _settings(fresh=False): return dict(CFG)
sys.modules["app.settings_store"] = types.SimpleNamespace(get_settings=_settings)

try:
    import fastapi  # noqa: F401
    HAVE_FASTAPI = True
except ImportError:  # offline: minimal stand-ins so the handlers can be called directly
    HAVE_FASTAPI = False
    class _HTTPException(Exception):
        def __init__(self, status_code, detail=""): self.status_code = status_code
    class _Router:
        def __init__(self, *a, **k): pass
        def get(self, *a, **k): return lambda f: f
        def post(self, *a, **k): return lambda f: f
    sys.modules["fastapi"] = types.SimpleNamespace(APIRouter=_Router, HTTPException=_HTTPException, Request=object,
                                                   Depends=lambda f=None: f)

from app import ads_core, ads_postback  # noqa: E402


class Req:
    def __init__(self, method="POST", body=None, **q): self.method, self._b, self.query_params = method, body, q
    async def json(self): return self._b


def hook(body=None, key=KEY, **q):
    return asyncio.run(ads_postback.tads_webhook(Req(body=body, key=key, **q)))


class Webhook(unittest.TestCase):
    def setUp(self):
        for c in (DBI.ad_sessions, DBI.ad_stats, DBI.users): c.docs.clear()
        CFG.clear()
        CFG.update({"tads_postback_key": KEY, "ads": ads_core.normalize({"enabled": True, "tads_enabled": True, "tads_widget_id": "77"})})
        now = time.time()
        DBI.ad_sessions.docs["old"] = {"_id": "old", "tg_id": 42, "network": "tads", "ts": now - 30}
        DBI.ad_sessions.docs["new"] = {"_id": "new", "tg_id": 42, "network": "tads", "ts": now - 5}
        DBI.ad_sessions.docs["mon"] = {"_id": "mon", "tg_id": 42, "network": "monetag", "ts": now - 1}

    def day(self): return DBI.ad_stats.docs.get(ads_core.day_key(), {})

    def test_bad_key(self):
        if not HAVE_FASTAPI:
            with self.assertRaises(Exception): hook(key="nope", body={"telegram_id": "42"})
        else:
            with self.assertRaises(Exception): hook(key="nope", body={"telegram_id": "42"})

    def test_view_marks_newest_open_tads_attempt(self):
        r = hook(body={"telegram_id": "42", "widget_id": "77"})
        self.assertTrue(r["matched"])
        s = DBI.ad_sessions.docs
        self.assertEqual(s["new"]["pb_impression_reward"], "valued")
        self.assertNotIn("pb_impression", s["old"]); self.assertNotIn("pb_impression", s["mon"])   # other attempts untouched
        d = self.day(); self.assertEqual((d["tads_wh_views"], d["tads_wh_matched"]), (1, 1))

    def test_one_view_confirms_one_attempt(self):
        hook(body={"telegram_id": 42, "widget_id": "77"}); hook(body={"telegram_id": 42, "widget_id": "77"})
        self.assertIn("pb_impression", DBI.ad_sessions.docs["new"]); self.assertIn("pb_impression", DBI.ad_sessions.docs["old"])
        self.assertFalse(hook(body={"telegram_id": 42, "widget_id": "77"})["matched"])             # nothing left to confirm

    def test_unknown_user_wrong_widget_and_ping(self):
        self.assertFalse(hook(body={"telegram_id": "7", "widget_id": "77"})["matched"])
        self.assertFalse(hook(body={"telegram_id": "42", "widget_id": "999"})["matched"])
        self.assertTrue(hook(body={"widget_id": "77"}).get("ignored"))
        self.assertTrue(hook(method="GET", telegram_id="{telegram_id}").get("ignored"))
        self.assertNotIn("pb_impression", DBI.ad_sessions.docs["new"])
        self.assertEqual(self.day()["tads_wh_unmatched"], 2)

    def test_old_attempt_is_not_matched(self):
        DBI.ad_sessions.docs["new"]["ts"] = time.time() - 3600; DBI.ad_sessions.docs["old"]["ts"] = time.time() - 3600
        self.assertFalse(hook(body={"telegram_id": "42", "widget_id": "77"})["matched"])

    def test_strict_claim_needs_the_webhook(self):
        s = DBI.ad_sessions.docs["new"]; s["ts"] = time.time() - 10
        self.assertEqual(ads_core.claim_decision(s, 42, True, time.time()), "pending")
        hook(body={"telegram_id": "42", "widget_id": "77"})
        self.assertEqual(ads_core.claim_decision(DBI.ad_sessions.docs["new"], 42, True, time.time()), "grant")


if __name__ == "__main__":
    unittest.main()
