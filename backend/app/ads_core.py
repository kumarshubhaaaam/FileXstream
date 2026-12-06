"""Ad settings (Monetag + Tads.me): validation, public view, rotation and the 24-hour cap. Pure functions, no I/O."""
import hmac
import math
import re
import secrets
import time
from typing import Mapping

FORMATS = ("interstitial", "pop")  # Monetag: rewarded interstitial / rewarded popup (both use the same zone id)
EVENTS = ("requested", "completed", "failed", "skipped")

# ---- Rotation + fixed daily cap. Not configurable on purpose: a user can watch at most NETWORK_DAILY_CAP Monetag ads
# and NETWORK_DAILY_CAP Tads ads inside any rolling 24 hours (10 in total), alternating Monetag -> Tads -> Monetag ...
NETWORKS = ("monetag", "tads")
NETWORK_DAILY_CAP = 5
WINDOW_S = 24 * 3600
TADS_MATCH_WINDOW_S = 600  # a Tads webhook is matched to the user's newest open Tads attempt of the last 10 minutes
# Tads counters in the daily ad_stats document ("tads_" + event for in-app events, tads_wh_* for webhook hits).
TADS_EVENTS = tuple(f"tads_{e}" for e in EVENTS)
TADS_WH = ("tads_wh_views", "tads_wh_matched", "tads_wh_unmatched")

# Server-to-server counters that Monetag postbacks add to the daily ad_stats document.
PB_COUNTS = ("pb_impressions", "pb_valued", "pb_not_valued", "pb_clicks", "pb_unmatched", "pb_mismatch")
PB_EVENT_TYPES = ("impression", "click")
PB_REWARDS = ("valued", "not_valued")
# Macros Monetag replaces in the postback URL (docs.monetag.com -> Postbacks -> Configuration).
PB_MACROS = ("ymid", "zone_id", "sub_zone_id", "event_type", "reward_event_type", "estimated_price", "request_var", "telegram_id")
_YMID = re.compile(r"[A-Za-z0-9_-]{8,64}")

# One ad unlocks `videos_per_ad` free videos. strict = grant only after Monetag's postback says the view was paid.
DEFAULTS = {"enabled": False, "zone_id": "", "format": "interstitial", "videos_per_ad": 3, "strict": False, "timeout_s": 45,
            "monetag_enabled": True,
            # Tads.me fullscreen widget. tads_strict = grant only after Tads' webhook confirmed the view (server-side check).
            "tads_enabled": False, "tads_widget_id": "", "tads_strict": False, "tads_debug": False}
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
    out["monetag_enabled"] = bool(raw.get("monetag_enabled", True))
    wid = str(raw.get("tads_widget_id", "") or "").strip()
    if wid and not re.fullmatch(r"\d{1,12}", wid):
        raise AdsError("Tads widget ID must be the number from your Tads dashboard (Publisher → Widgets → #ID)")
    out["tads_widget_id"] = wid
    out["tads_enabled"] = bool(raw.get("tads_enabled", False))
    out["tads_strict"] = bool(raw.get("tads_strict", False))
    out["tads_debug"] = bool(raw.get("tads_debug", False))
    if out["tads_enabled"] and not wid:
        raise AdsError("Enter your Tads widget ID before turning Tads on")
    if out["enabled"] and not active_networks(out):
        raise AdsError("Enter your Monetag zone ID or turn Tads on (with its widget ID) before turning ads on")
    return out


def current(settings_doc: dict) -> dict:
    return {**DEFAULTS, **(settings_doc.get("ads") or {})}


def active_networks(a: dict) -> list[str]:
    """Networks that are switched on AND configured, in rotation order."""
    out = []
    if a.get("monetag_enabled", True) and a.get("zone_id"):
        out.append("monetag")
    if a.get("tads_enabled") and a.get("tads_widget_id"):
        out.append("tads")
    return out


def public_view(settings_doc: dict) -> dict | None:
    """What the Mini App may see. None when ads are off or no network is configured."""
    a = current(settings_doc)
    nets = active_networks(a)
    if not (a["enabled"] and nets):
        return None
    return {"zone_id": a["zone_id"] if "monetag" in nets else "", "format": a["format"], "videos_per_ad": a["videos_per_ad"],
            "timeout_s": a["timeout_s"], "networks": nets, "daily_cap": NETWORK_DAILY_CAP,
            "tads_widget_id": a["tads_widget_id"] if "tads" in nets else "", "tads_debug": bool(a["tads_debug"])}


def strict_for(a: dict, network: str) -> bool:
    return bool(a["tads_strict"] if network == "tads" else a["strict"])


# ------------------------------------------------------------------ rotation + daily cap
def usage(claims: Mapping[str, list], now: float) -> dict:
    """Per network: ads used / left inside the rolling 24 h, and when the next slot frees up (only if at the cap).
    `claims` = {network: [timestamps of ads that were granted]}."""
    out = {}
    for n in NETWORKS:
        win = sorted(float(t) for t in claims.get(n, []) if 0 <= now - float(t) < WINDOW_S)
        full = len(win) >= NETWORK_DAILY_CAP
        out[n] = {"used": len(win), "left": max(0, NETWORK_DAILY_CAP - len(win)),
                  "reset_at": win[len(win) - NETWORK_DAILY_CAP] + WINDOW_S if full else None}
    return out


def last_network(claims: Mapping[str, list], now: float) -> str | None:
    """The network of the user's most recent granted ad inside the window (drives the alternation)."""
    best, best_t = None, 0.0
    for n in NETWORKS:
        for t in claims.get(n, []):
            if 0 <= now - float(t) < WINDOW_S and float(t) > best_t:
                best, best_t = n, float(t)
    return best


def pick_network(active: list[str], claims: Mapping[str, list], now: float, skip: tuple = ()) -> str | None:
    """Next network in the rotation that is still under its daily cap. None = nothing left (or all skipped)."""
    u = usage(claims, now)
    ok = [n for n in active if u[n]["left"] > 0 and n not in skip]
    if not ok:
        return None
    last = last_network(claims, now)
    i = NETWORKS.index(last) + 1 if last in NETWORKS else 0
    for n in NETWORKS[i:] + NETWORKS[:i]:
        if n in ok:
            return n
    return None


def status(active: list[str], claims: Mapping[str, list], now: float) -> dict:
    """What the app shows: ads left today and, when nothing is left, when the next slot opens."""
    u = usage(claims, now)
    nets = {n: u[n] for n in active}
    left = sum(v["left"] for v in nets.values())
    resets = [v["reset_at"] for v in nets.values() if v["reset_at"]]
    return {"left": left, "cap": NETWORK_DAILY_CAP * len(active), "networks": nets,
            "reset_at": min(resets) if (left == 0 and resets) else None}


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
    total.update({e: 0 for e in (*PB_COUNTS, *TADS_EVENTS, *TADS_WH)})
    revenue = 0.0
    for r in rows:
        for e in (*EVENTS, *PB_COUNTS, *TADS_EVENTS, *TADS_WH):
            total[e] += int(r.get(e, 0) or 0)
        revenue += float(r.get("pb_revenue", 0) or 0)
    shown = total["completed"] + total["failed"]
    total["completion_rate"] = round(100 * total["completed"] / shown, 1) if shown else None
    # Share of Monetag-confirmed impressions that were actually paid (valued) views.
    total["valued_rate"] = round(100 * total["pb_valued"] / total["pb_impressions"], 1) if total["pb_impressions"] else None
    total["pb_revenue"] = round(revenue, 4)
    t_shown = total["tads_completed"] + total["tads_failed"]
    total["tads_completion_rate"] = round(100 * total["tads_completed"] / t_shown, 1) if t_shown else None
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


# ------------------------------------------------------------------ Tads webhook (server-to-server)
def tads_postback_url(public_url: str, key: str) -> str:
    """URL to paste into Tads (widget -> Webhook URL). Tads POSTs {telegram_id, widget_id} when a fullscreen ad was viewed."""
    return f"{public_url.rstrip('/')}/api/ads/tads-postback?key={key}"


def parse_tads(q: Mapping) -> dict:
    def g(name: str, limit: int = 32) -> str:
        v = str(q.get(name, "") or "").strip()[:limit]
        return "" if v.startswith("{") else v

    tg = g("telegram_id")
    return {"telegram_id": int(tg) if tg.isdigit() else None, "widget_id": g("widget_id")}
