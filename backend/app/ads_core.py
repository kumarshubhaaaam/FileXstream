"""Monetag (Telegram Mini App) ad settings: validation and public view. Pure functions, no I/O."""
import re
import time

FORMATS = ("interstitial", "pop")  # rewarded interstitial / rewarded popup (both use the same zone id)
EVENTS = ("requested", "completed", "failed", "skipped")

DEFAULTS = {"enabled": False, "zone_id": "", "format": "interstitial", "every_n": 1, "cooldown_s": 0, "timeout_s": 45}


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
    for key, lo, hi, label in (("every_n", 1, 50, "Show an ad every N watches"), ("cooldown_s", 0, 3600, "Cooldown"),
                               ("timeout_s", 10, 120, "Ad timeout")):
        try:
            v = int(raw.get(key, DEFAULTS[key]))
        except (TypeError, ValueError):
            raise AdsError(f"{label} must be a number")
        if not lo <= v <= hi:
            raise AdsError(f"{label} must be between {lo} and {hi}")
        out[key] = v
    out["enabled"] = bool(raw.get("enabled", False))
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
    return {"zone_id": a["zone_id"], "format": a["format"], "every_n": a["every_n"],
            "cooldown_s": a["cooldown_s"], "timeout_s": a["timeout_s"]}


def day_key(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts if ts is not None else time.time()))


def summarize(rows: list[dict]) -> dict:
    total = {e: 0 for e in EVENTS}
    for r in rows:
        for e in EVENTS:
            total[e] += int(r.get(e, 0) or 0)
    shown = total["completed"] + total["failed"]
    total["completion_rate"] = round(100 * total["completed"] / shown, 1) if shown else None
    return total
