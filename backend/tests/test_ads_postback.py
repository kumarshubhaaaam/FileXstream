"""Postback endpoint flow with MongoDB faked."""
import asyncio, os, sys, types, unittest

os.environ["SECRET_KEY"] = "unit-test-secret-key-123456"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
KEY = "k" * 32


class Res:
    def __init__(self, n): self.modified_count = n; self.matched_count = n


class Coll:
    def __init__(self): self.docs = {}
    async def find_one(self, q):
        d = self.docs.get(q["_id"]); return dict(d) if d else None
    async def update_one(self, q, ops, upsert=False):
        d = self.docs.get(q["_id"])
        if d is None and not upsert: return Res(0)
        if d is not None and any(k != "_id" and isinstance(v, dict) and "$exists" in v and (k in d) != v["$exists"] for k, v in q.items()):
            return Res(0)
        d = self.docs.setdefault(q["_id"], {"_id": q["_id"]})
        d.update(ops.get("$set", {}))
        for k, v in ops.get("$inc", {}).items(): d[k] = d.get(k, 0) + v
        return Res(1)


class DB:
    def __init__(self): self.ad_sessions = Coll(); self.ad_stats = Coll()


DBI = DB()
sys.modules["app.db"] = types.SimpleNamespace(get_db=lambda: DBI)
sys.modules["app.settings_store"] = types.SimpleNamespace(get_settings=None)


async def _settings(fresh=False): return {"ads_postback_key": KEY}
sys.modules["app.settings_store"].get_settings = _settings

try:
    import fastapi  # noqa: F401
except ImportError:  # offline: minimal stand-in so the handler can be called directly
    class _HTTPException(Exception):
        def __init__(self, status_code, detail=""): self.status_code = status_code
    class _Router:
        def __init__(self, *a, **k): pass
        def get(self, *a, **k): return lambda f: f
        def post(self, *a, **k): return lambda f: f
    sys.modules["fastapi"] = types.SimpleNamespace(APIRouter=_Router, HTTPException=_HTTPException, Request=object)

from fastapi import HTTPException  # noqa: E402
from app import ads_core, ads_postback  # noqa: E402


class Req:
    def __init__(self, **q): self.query_params = q


def run(**q): return asyncio.run(ads_postback.monetag_postback(Req(**q)))


class T(unittest.TestCase):
    def setUp(self):
        DBI.ad_sessions.docs.clear(); DBI.ad_stats.docs.clear()
        self.y = ads_core.new_ymid()
        DBI.ad_sessions.docs[self.y] = {"_id": self.y, "tg_id": 42}

    def day(self): return DBI.ad_stats.docs.get(ads_core.day_key(), {})

    def test_bad_key(self):
        with self.assertRaises(HTTPException) as c: run(key="nope", ymid=self.y, event_type="impression")
        self.assertEqual(c.exception.status_code, 403)
        with self.assertRaises(HTTPException): run(ymid=self.y, event_type="impression")

    def test_impression_valued_counted_once(self):
        q = dict(key=KEY, ymid=self.y, event_type="impression", reward_event_type="valued", estimated_price="0.002", telegram_id="42")
        self.assertTrue(run(**q)["matched"])
        self.assertTrue(run(**q).get("duplicate"))  # retry must not double count
        d = self.day()
        self.assertEqual((d["pb_impressions"], d["pb_valued"]), (1, 1)); self.assertAlmostEqual(d["pb_revenue"], 0.002)

    def test_not_valued_and_click(self):
        run(key=KEY, ymid=self.y, event_type="impression", reward_event_type="not_valued")
        run(key=KEY, ymid=self.y, event_type="click", estimated_price="0.01")
        d = self.day()
        self.assertEqual((d["pb_not_valued"], d["pb_clicks"], d.get("pb_valued", 0)), (1, 1, 0))

    def test_unknown_ymid_and_wrong_user(self):
        self.assertFalse(run(key=KEY, ymid="deadbeefdeadbeef00", event_type="impression")["matched"])
        self.assertFalse(run(key=KEY, ymid=self.y, event_type="impression", telegram_id="7")["matched"])
        d = self.day(); self.assertEqual((d["pb_unmatched"], d["pb_mismatch"]), (1, 1)); self.assertNotIn("pb_impressions", d)

    def test_test_ping_ignored(self):
        self.assertTrue(run(key=KEY, ymid="{ymid}", event_type="{event_type}").get("ignored"))


if __name__ == "__main__":
    unittest.main()
