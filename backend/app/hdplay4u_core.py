"""HDPlay4u: pure helpers (URL detection, IMDb/season/episode parsing, template building, API response parsing).

No network and no settings access here, so it is fully unit-testable. Nothing in this module bypasses any
restriction: it only reads identifiers out of a link the user pasted and builds URLs from templates the
administrator copied from HDPlay4u's own (authorized) API / embed documentation.
"""
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

IMDB_RE = re.compile(r"\btt\d{7,10}\b", re.I)
MAX_SEASON, MAX_EPISODE = 999, 9999

# season/episode written in the path, most specific first
_SE_PATTERNS = (
    re.compile(r"/(?:s|season)[-_/ ]?(\d{1,3})[-_/ ]*(?:e|ep|episode)[-_/ ]?(\d{1,4})(?:/|$|\.)", re.I),   # /s-05/ep-01  /s01e02  /season-1/episode-2
    re.compile(r"/(?:tt\d{7,10})/(\d{1,3})[-x/](\d{1,4})(?:/|$)", re.I),                                  # /tt123/1/2  /tt123/1-2  /tt123/1x2
)
_Q_SEASON, _Q_EPISODE = ("season", "s"), ("episode", "ep", "e")


class HDError(Exception):
    def __init__(self, message: str, code: str = "unsupported"):
        super().__init__(message)
        self.message, self.code = message, code


@dataclass(frozen=True)
class Target:
    imdb: str
    season: int | None = None
    episode: int | None = None

    @property
    def is_episode(self) -> bool:
        return self.season is not None

    @property
    def label(self) -> str:
        return f"IMDb {self.imdb}" + (f" · S{self.season:02d}E{self.episode:02d}" if self.is_episode else "")


def _num(v: str | None, hi: int, lo: int) -> int | None:
    if v is None or not v.strip().isdigit():
        return None
    n = int(v)
    return n if lo <= n <= hi else None


def host_matches(host: str, hosts: list[str]) -> bool:
    host = (host or "").lower()
    return any(host == h.lower() for h in hosts)


def parse_target(url: str) -> Target:
    """Link -> Target. Raises HDError with a clear reason for anything that is not a movie / episode link."""
    p = urlsplit(url)
    q = {k.lower(): v for k, v in parse_qs(p.query).items()}
    path = p.path
    m = IMDB_RE.search(path) or IMDB_RE.search((q.get("imdb") or q.get("imdb_id") or q.get("id") or [""])[0])
    if not m:
        raise HDError("This HDPlay4u link has no IMDb ID (expected something like tt0111161)", "unsupported")
    imdb = m.group(0).lower()

    season = episode = None
    for rx in _SE_PATTERNS:
        sm = rx.search(path)
        if sm:
            season, episode = _num(sm.group(1), MAX_SEASON, 0), _num(sm.group(2), MAX_EPISODE, 1)
            break
    else:
        qs = next((q[k][0] for k in _Q_SEASON if k in q), None)
        qe = next((q[k][0] for k in _Q_EPISODE if k in q), None)
        if qs is not None or qe is not None:
            season, episode = _num(qs, MAX_SEASON, 0), _num(qe, MAX_EPISODE, 1)
            if season is None or episode is None:
                raise HDError("The season or episode number in this link is invalid", "unsupported")
    if (season is None) != (episode is None):
        raise HDError("The season or episode number in this link is invalid", "unsupported")
    if season is None and re.search(r"/(tv|series|show|episode|season)s?(/|$)", path, re.I):
        raise HDError("This is a series link without a season and episode number", "unsupported")
    return Target(imdb, season, episode)


def build_url(template: str, t: Target) -> str:
    """Fill {imdb} {season} {episode} in an admin-supplied template. Values are validated digits / tt-ids only."""
    s2 = f"{t.season:02d}" if t.season is not None else ""
    e2 = f"{t.episode:02d}" if t.episode is not None else ""
    return (template.replace("{imdb}", t.imdb).replace("{season2}", s2).replace("{episode2}", e2).replace("{season}", str(t.season if t.season is not None else ""))
            .replace("{episode}", str(t.episode if t.episode is not None else "")))


def _quality(label) -> int:
    m = re.search(r"(\d{3,4})", str(label or ""))
    return int(m.group(1)) if m else 0


def _url_of(v) -> str:
    return v.strip() if isinstance(v, str) and v.strip().lower().startswith(("http://", "https://")) else ""


def _unwrap(raw):
    if isinstance(raw, dict):
        for k in ("result", "data"):
            if isinstance(raw.get(k), dict):
                return {**raw, **raw[k]}
    return raw if isinstance(raw, dict) else {}


def parse_api(raw, prefer: str = "hls") -> dict:
    """Tolerant parse of the provider's JSON. Returns {stream, kind, title, thumbnail, duration}. Raises HDError."""
    d = _unwrap(raw)
    status = d.get("status")
    if d.get("error") or d.get("success") is False or (isinstance(status, int) and status >= 400):
        msg = str(d.get("message") or d.get("error") or "")
        if re.search(r"not.?found|unavailable|no (such )?(episode|movie|title)", msg, re.I) or status == 404:
            raise HDError("This title or episode is not available on HDPlay4u", "expired")
        raise HDError("HDPlay4u could not provide this video", "unreachable")
    hls = _url_of(d.get("hls") or d.get("hls_url") or d.get("m3u8") or d.get("hls_direct"))
    mp4s: list[tuple[int, str]] = []
    srcs = d.get("sources") or d.get("versions") or d.get("streams") or []
    for s in srcs if isinstance(srcs, list) else []:
        if not isinstance(s, dict):
            continue
        u = _url_of(s.get("url") or s.get("file") or s.get("src"))
        if not u:
            continue
        typ = str(s.get("type") or s.get("format") or "").lower()
        if ".m3u8" in u.lower() or "mpegurl" in typ or typ == "hls":
            hls = hls or u
        elif ".mp4" in u.lower() or "mp4" in typ or not typ:
            mp4s.append((_quality(s.get("quality") or s.get("label") or s.get("name")), u))
    direct = _url_of(d.get("mp4") or d.get("url") or d.get("file"))
    if direct:
        if ".m3u8" in direct.lower():
            hls = hls or direct
        else:
            mp4s.append((0, direct))
    mp4 = max(mp4s, key=lambda x: x[0])[1] if mp4s else ""
    if not hls and not mp4:
        raise HDError("HDPlay4u returned no playable stream for this title", "unsupported")
    order = [(hls, "hls"), (mp4, "native")] if prefer != "mp4" else [(mp4, "native"), (hls, "hls")]
    stream, kind = next((u, k) for u, k in order if u)
    try:
        dur = float(d.get("duration") or d.get("runtime") or 0)
    except (TypeError, ValueError):
        dur = 0.0
    return {"stream": stream, "kind": kind, "title": str(d.get("title") or d.get("name") or "")[:200],
            "thumbnail": _url_of(d.get("poster") or d.get("thumbnail") or d.get("image")), "duration": dur}


def frame_blocked(headers, origin: str) -> str:
    """Why a page refuses to be shown inside `origin` (X-Frame-Options / CSP frame-ancestors), or "" if it allows it."""
    h = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    xfo = h.get("x-frame-options", "").lower()
    if "deny" in xfo or "sameorigin" in xfo:
        return f"X-Frame-Options: {xfo.strip()}"
    for part in h.get("content-security-policy", "").split(";"):
        toks = part.split()
        if toks and toks[0].lower() == "frame-ancestors":
            srcs = [x.lower() for x in toks[1:]]
            if not origin:
                return ""
            host = origin.lower().split("://", 1)[-1]
            for x in srcs:
                if x in ("*", "https:") or x.rstrip("/") == origin.lower():
                    return ""
                if x.startswith("https://*.") and host.endswith(x[len("https://*"):]):
                    return ""
            return "CSP frame-ancestors: " + " ".join(srcs)
    return ""


def parse_meta(html: str) -> dict:
    """og:title / og:image from the head of a public page (metadata only, same as a link preview)."""
    def og(prop):
        m = (re.search(r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]*content=["\']([^"\']*)' % re.escape(prop), html, re.I)
             or re.search(r'<meta[^>]+content=["\']([^"\']*)["\'][^>]*(?:property|name)=["\']%s["\']' % re.escape(prop), html, re.I))
        return m.group(1).strip() if m else ""
    title = re.sub(r"\s*[—–|-]\s*HDPlay4u\s*$", "", og("og:title") or "", flags=re.I)
    return {"title": title[:200], "thumbnail": _url_of(og("og:image"))}
