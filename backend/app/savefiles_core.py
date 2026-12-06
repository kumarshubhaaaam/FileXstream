"""Pure SaveFiles helpers: link parsing, response parsing, eligibility rules, redaction.

No network, database or third-party imports here so the logic is easy to unit test.
"""
import re
from urllib.parse import urlsplit


class SFError(Exception):
    """A SaveFiles problem with a user-safe message and a machine code."""

    def __init__(self, message: str, code: str = "unsupported"):
        super().__init__(message)
        self.message = message
        self.code = code


# ------------------------------------------------------------------ normalisation
def as_int(v, default: int = 0) -> int:
    try:
        if isinstance(v, bool):
            return int(v)
        return int(float(str(v).strip()))
    except (TypeError, ValueError):
        return default


def as_float(v, default: float = 0.0) -> float:
    try:
        return float(str(v).strip())
    except (TypeError, ValueError):
        return default


def as_str(v) -> str:
    return "" if v is None else str(v).strip()


def flag(v) -> bool | None:
    """Normalise 1/"1"/true/"yes" -> True, 0/"0"/false/"no" -> False, missing/other -> None."""
    if v is None or v == "":
        return None
    s = str(v).strip().lower()
    if s in ("1", "true", "yes", "on"):
        return True
    if s in ("0", "false", "no", "off"):
        return False
    return None


# ------------------------------------------------------------------ links
_PREFIXES = {"d", "e", "v", "f", "embed", "file"}
CODE_RE = re.compile(r"[A-Za-z0-9_-]{4,64}")


def extract_code(url_or_code: str) -> str:
    """Pull the file code from a SaveFiles link (or accept a bare code)."""
    raw = (url_or_code or "").strip()
    if not raw:
        raise SFError("This SaveFiles link looks invalid", "invalid_code")
    if "/" in raw or "." in raw:
        parts = [p for p in urlsplit(raw if "//" in raw else "//" + raw).path.split("/") if p]
        parts = [p for p in parts if p.lower() not in _PREFIXES]
        raw = parts[-1] if parts else ""
    raw = re.sub(r"\.html?$", "", raw, flags=re.I)
    raw = re.sub(r"^embed-", "", raw, flags=re.I)
    if not CODE_RE.fullmatch(raw):
        raise SFError("This SaveFiles link looks invalid", "invalid_code")
    return raw


# ------------------------------------------------------------------ redaction
_KEY_QS = re.compile(r"(?i)((?:^|[?&;\s])(?:key|api_key|apikey|token|access_token)=)[^&\s\"'<>]+")
_BEARER = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]+")


def redact(text: str, *secrets: str) -> str:
    out = as_str(text)
    for s in secrets:
        if s and len(s) >= 4:
            out = out.replace(s, "[redacted]")
    out = _KEY_QS.sub(r"\1[redacted]", out)
    out = _BEARER.sub(r"\1[redacted]", out)
    return out[:500]


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) < 12:
        return "•" * 8
    return "•" * 8 + key[-4:]


# ------------------------------------------------------------------ envelopes
def parse_envelope(data) -> object:
    """Validate the top-level {"msg","status","result"} envelope and return `result`."""
    if not isinstance(data, dict):
        raise SFError("SaveFiles returned an unexpected response", "malformed")
    status = as_int(data.get("status"), 200)
    msg = as_str(data.get("msg")).lower()
    if status in (401, 403) or "invalid key" in msg or "wrong key" in msg or "invalid api" in msg:
        raise SFError("The SaveFiles API key was rejected", "invalid_key")
    if status == 429 or "too many" in msg or "rate limit" in msg:
        raise SFError("SaveFiles is rate limiting requests, try again shortly", "rate_limited")
    if status in (404, 410):
        raise SFError("This SaveFiles video does not exist or has been deleted", "expired")
    if status != 200:
        raise SFError("SaveFiles returned an error", "unreachable")
    if "result" not in data:
        raise SFError("SaveFiles returned an unexpected response", "malformed")
    return data["result"]


def _first(result):
    if isinstance(result, list):
        if not result:
            raise SFError("This SaveFiles video does not exist or has been deleted", "expired")
        result = result[0]
    if not isinstance(result, dict):
        raise SFError("SaveFiles returned an unexpected response", "malformed")
    return result


def _pick(item: dict, names: str):
    for n in (x.strip() for x in names.split(",")):
        if n and item.get(n) not in (None, "", []):
            return item[n]
    return None


# ------------------------------------------------------------------ file info
def parse_file_info(data, fields: dict, requested_code: str = "") -> dict:
    """Parse /file/info and return normalised values. `fields` maps title/thumb/duration to API field names."""
    item = _first(parse_envelope(data))
    st = as_int(item.get("status"), 200)
    if st in (404, 410):
        raise SFError("This SaveFiles video does not exist or has been deleted", "expired")
    if st in (401, 403):
        raise SFError("This SaveFiles video is private or restricted", "forbidden")
    if st == 429:
        raise SFError("SaveFiles is rate limiting requests, try again shortly", "rate_limited")
    if st != 200:
        raise SFError("SaveFiles returned an error", "unreachable")
    code = as_str(item.get("file_code")) or requested_code
    if requested_code and code and code != requested_code:
        raise SFError("SaveFiles returned an unexpected response", "malformed")
    return {
        "file_code": code,
        "title": as_str(_pick(item, fields["title"])),
        "thumbnail": as_str(_pick(item, fields["thumb"])),
        "duration": as_float(_pick(item, fields["duration"])),
        "canplay": flag(item.get("canplay")),
        "public": flag(item.get("file_public")),
        "premium_only": flag(item.get("file_premium_only")),
        "adult": flag(item.get("file_adult")),
    }


DEFAULT_MODERATION = {"require_approval": True, "allow_unverified": False, "require_public": True, "block_premium_only": True, "max_duration_s": 0, "blocked_words": []}


def check_eligibility(info: dict, mod: dict | None = None) -> None:
    """Raise SFError unless the video may be streamed. Adult/unverified content is always rejected."""
    mod = {**DEFAULT_MODERATION, **(mod or {})}
    if info["adult"] is None or info["public"] is None:
        # Flags missing: we cannot verify the content, so we do not stream it.
        raise SFError("This video could not be verified and cannot be played", "unverified")
    if info["adult"]:
        raise SFError("This video is not available (content policy)", "prohibited")
    if mod["require_public"] and not info["public"]:
        raise SFError("This SaveFiles video is private or restricted", "forbidden")
    if mod["block_premium_only"] and info["premium_only"]:
        raise SFError("This SaveFiles video is restricted and cannot be played here", "forbidden")
    if info["canplay"] is False:
        raise SFError("This video is still being processed. Please try again later", "encoding")
    if info["canplay"] is None:
        raise SFError("Playback is not available for this video", "unavailable")
    title = info["title"].lower()
    for w in mod.get("blocked_words") or []:
        if w and w.lower() in title:
            raise SFError("This video is not available (content policy)", "prohibited")
    cap = as_int(mod.get("max_duration_s"))
    if cap and info["duration"] > cap:
        raise SFError("This video is longer than the allowed limit", "prohibited")


# ------------------------------------------------------------------ delivery
_NAME_RANK = {"o": 50, "h": 40, "n": 30, "l": 20, "x": 10}


def _rank(v: dict) -> tuple:
    name = v["name"].lower()
    m = re.search(r"(\d{3,4})", name)
    q = int(m.group(1)) if m else _NAME_RANK.get(name, 0)
    return (q, v["size"])


def parse_delivery(data) -> dict:
    """Parse the nested delivery response (result.versions[], result.hls_direct, ...)."""
    item = _first(parse_envelope(data))
    versions = []
    raw = item.get("versions")
    if raw is not None and not isinstance(raw, list):
        raise SFError("SaveFiles returned an unexpected response", "malformed")
    for v in raw or []:
        if not isinstance(v, dict):
            continue
        url = as_str(v.get("url"))
        if url:
            versions.append({"url": url, "name": as_str(v.get("name")), "size": as_int(v.get("size"))})
    hls = item.get("hls_direct")
    hls = as_str(hls) if isinstance(hls, str) else ""
    if not versions and not hls:
        raise SFError("Playback is not available for this video", "unavailable")
    return {"versions": versions, "hls": hls, "duration": as_float(item.get("file_length")),
            "thumbnail": as_str(item.get("player_img"))}


def pick_stream(d: dict) -> tuple[str, str]:
    """Return (url, kind). Prefer the HLS manifest; otherwise the best MP4/WebM version."""
    if d["hls"]:
        return d["hls"], "hls"
    for v in sorted(d["versions"], key=_rank, reverse=True):
        path = urlsplit(v["url"]).path.lower()
        if path.endswith(".m3u8"):
            return v["url"], "hls"
        if path.endswith(".mpd"):
            continue
        return v["url"], "native"
    raise SFError("Playback is not available for this video", "unavailable")
