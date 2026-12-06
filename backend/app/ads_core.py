"""Monetag (Telegram Mini App) ad settings: validation and public view. Pure functions, no I/O."""
import hmac
import math
import re
import secrets
import time
from typing import Mapping

FORMATS = ("interstitial", "pop")  # rewarded interstitial / rewarded popup (both use the same zone id)
EVENTS = ("requested", "completed", "failed", "skipped")

# Server-to-server counters that Monetag postbacks add to the daily ad_stats document.
PB_COUNTS = ("pb_impressions", "pb_valued", "pb_not_valued", "pb_clicks", "pb_unmatched", "pb_mismatch")
PB_EVENT_TYPES = ("impression", "click")
PB_REWARDS = ("valued", "not_valued")
# Macros Monetag replaces in the postback URL (docs.monetag.com -> Postbacks -> Configuration).
PB_MACROS = ("ymid", "zone_id", "sub_zone_id", "event_type", "reward_event_type", "estimated_price", "request_var", "telegram_id")
_YMID = re.compile(r"[A-Za-z0-9_-]{8,64}")

# One ad unlocks `videos_per_ad` free videos. strict = grant only after Monetag's postback says the view was paid.
DEFAULTS = {"enabled": False, "zone_id": "", "format": "interstitial", "videos_per_ad": 3, "strict": False, "timeout_s": 45}
MIN_AD_SECONDS = 3  # a claim sooner than this after ad start can't be a real view


class AdsError(ValueError):
    pass


def normalize(raw: dict) -> dict:
    """Validate an admin-submitted ads config and return a clean dict (raises AdsError)."""
    out = dict(DEFAULTS)
    zone = str(raw.get("zone_id", "") or "").strip()
    if zone and not re.fullmatch(r"\d{4,12}", zone):
        raise AdsError("Zone ID must be the numeric zone ID from your Monetag dashboard")
    out["zone_id"] = zone
    fmt = str(raw.get("format", "interstitial"))
    if fmt not in FORMATS:
        raise AdsError("Unknown ad format")
    out["format"] = fmt
    for key, lo, hi, label in (("videos_per_ad", 1, 50, "Free videos per ad"), ("timeout_s", 10, 120, "Ad timeout")):
        try:
            v = int(raw.get(key, DEFAULTS[key]))
        except (TypeError, ValueError):
            raise AdsError(f"{label} must be a number")
        if not lo <= v <= hi:
            raise AdsError(f"{label} must be between {lo} and {hi}")
        out[key] = v
    out["enabled"] = bool(raw.get("enabled", False))
    out["strict"] = bool(raw.get("strict", False))
    if out["enabled"] and not out["zone_id"]:
        raise AdsError("Enter your Monetag zone ID before turning ads on")
    return out


def current(settings_doc: dict) -> dict:
    return {**DEFAULTS, **(settings_doc.get("ads") or {})}


def public_view(settings_doc: dict) -> dict | None:
    """What the Mini App may see. None when ads are off or not configured."""
    a = current(settings_doc)
    if not (a["enabled"] and a["zone_id"]):
        return None
    return {"zone_id": a["zone_id"], "format": a["format"], "videos_per_ad": a["videos_per_ad"],
            "timeout_s": a["timeout_s"]}


def claim_decision(sess: dict | None, tg_id: int, strict: bool, now: float) -> str:
    """Decide whether an ad attempt may be turned into free videos. Pure.
    -> 'grant' | 'pending' (strict: wait for the postback) | 'claimed' | 'invalid' | 'too_fast'."""
    if not sess or sess.get("tg_id") != tg_id:
        return "invalid"
    if sess.get("claimed"):
        return "claimed"
    if now - float(sess.get("ts", 0)) < MIN_AD_SECONDS:
        return "too_fast"
    if strict and sess.get("pb_impression_reward") != "valued":
        return "pending"
    return "grant"


def day_key(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts if ts is not None else time.time()))


def summarize(rows: list[dict]) -> dict:
    total: dict = {e: 0 for e in EVENTS}
    total.update({e: 0 for e in PB_COUNTS})
    revenue = 0.0
    for r in rows:
        for e in (*EVENTS, *PB_COUNTS):
            total[e] += int(r.get(e, 0) or 0)
        revenue += float(r.get("pb_revenue", 0) or 0)
    shown = total["completed"] + total["failed"]
    total["completion_rate"] = round(100 * total["completed"] / shown, 1) if shown else None
    # Share of Monetag-confirmed impressions that were actually paid (valued) views.
    total["valued_rate"] = round(100 * total["pb_valued"] / total["pb_impressions"], 1) if total["pb_impressions"] else None
    total["pb_revenue"] = round(revenue, 4)
    return total


# ------------------------------------------------------------------ postback (server-to-server)
def new_ymid() -> str:
    """One unguessable id per ad attempt. Sent to Monetag as `ymid` and echoed back in the postback."""
    return secrets.token_hex(10)


def valid_ymid(v: str) -> bool:
    return bool(_YMID.fullmatch(v or ""))


def make_key() -> str:
    return secrets.token_urlsafe(24)


def key_ok(given: str, expected: str) -> bool:
    return bool(expected) and bool(given) and hmac.compare_digest(given.encode(), expected.encode())


def postback_url(public_url: str, key: str) -> str:
    """The URL to paste into Monetag (Postbacks). Macros stay in {braces}; Monetag fills them per event."""
    q = "&".join(f"{m}={{{m}}}" for m in PB_MACROS)
    return f"{public_url.rstrip('/')}/api/ads/postback?key={key}&{q}"


def parse_postback(q: Mapping[str, str]) -> dict:
    """Clean the query Monetag sends. Unknown / unreplaced macros (e.g. a literal "{ymid}") become empty values."""
    def g(name: str, limit: int = 64) -> str:
        v = str(q.get(name, "") or "").strip()[:limit]
        return "" if v.startswith("{") else v

    ymid = g("ymid")
    event = g("event_type").lower()
    reward = g("reward_event_type").lower()
    try:
        price = float(g("estimated_price"))
        price = price if math.isfinite(price) and 0 <= price <= 100 else 0.0
    except ValueError:
        price = 0.0
    tg = g("telegram_id")
    zone = g("zone_id")
    return {
        "ymid": ymid if valid_ymid(ymid) else "",
        "event_type": event if event in PB_EVENT_TYPES else "",
        "reward": reward if reward in PB_REWARDS else "",
        "price": price,
        "zone_id": zone if zone.isdigit() else "",
        "sub_zone_id": g("sub_zone_id", 32),
        "request_var": g("request_var"),
        "telegram_id": int(tg) if tg.isdigit() else None,
    }
