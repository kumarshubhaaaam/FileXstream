"""Provider detection and resolution into a playback descriptor.

The browser plays media directly from the source (no server proxying), so server
bandwidth stays near zero. The server only validates the link and, where a provider
offers an official API, fetches metadata and an authorized playback URL.
"""
import re
from dataclasses import dataclass, asdict
from urllib.parse import parse_qs, urlsplit

from .config import settings
from .ssrf import UnsafeURL, safe_request, validate_url

PROVIDERS = {
    "mp4": "Direct MP4",
    "webm": "WebM",
    "hls": "HLS (.m3u8)",
    "dash": "MPEG-DASH (.mpd)",
    "savefiles": "SaveFiles",
    "youtube": "YouTube",
    "vimeo": "Vimeo",
}

MIME_MAP = {
    "video/mp4": ("mp4", "native"),
    "video/webm": ("webm", "native"),
    "application/vnd.apple.mpegurl": ("hls", "hls"),
    "application/x-mpegurl": ("hls", "hls"),
    "audio/mpegurl": ("hls", "hls"),
    "application/dash+xml": ("dash", "dash"),
}
EXT_MAP = {".mp4": ("mp4", "native"), ".m4v": ("mp4", "native"), ".webm": ("webm", "native"),
           ".m3u8": ("hls", "hls"), ".mpd": ("dash", "dash")}


class ResolveError(Exception):
    def __init__(self, message: str, code: str = "unsupported"):
        super().__init__(message)
        self.code = code


@dataclass
class Playback:
    provider: str
    kind: str  # native | hls | dash | embed
    src: str
    source_url: str
    title: str = ""
    thumbnail: str = ""
    duration: float = 0
    mixed_content: bool = False

    def dict(self) -> dict:
        return asdict(self)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def detect_provider(url: str) -> str | None:
    host = _host(url)
    path = urlsplit(url).path.lower()
    if host in settings.savefiles_hosts:
        return "savefiles"
    if host in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtube-nocookie.com"):
        return "youtube"
    if host in ("vimeo.com", "www.vimeo.com", "player.vimeo.com"):
        return "vimeo"
    for ext, (prov, _) in EXT_MAP.items():
        if path.endswith(ext):
            return prov
    return None


def _title_from_url(url: str) -> str:
    name = urlsplit(url).path.rstrip("/").split("/")[-1]
    name = re.sub(r"\.(mp4|m4v|webm|m3u8|mpd)$", "", name, flags=re.I)
    name = re.sub(r"[_\-.]+", " ", name).strip()
    return name[:120] or _host(url)


def _youtube_id(url: str) -> str | None:
    p = urlsplit(url)
    if p.hostname == "youtu.be":
        return p.path.strip("/").split("/")[0] or None
    if p.path.startswith(("/embed/", "/shorts/", "/live/")):
        return p.path.split("/")[2] or None
    return (parse_qs(p.query).get("v") or [None])[0]


def _vimeo_id(url: str) -> str | None:
    m = re.search(r"/(\d{6,12})(?:/|$|\?)", urlsplit(url).path + "/")
    return m.group(1) if m else None


async def _probe(url: str) -> tuple[str, str, str]:
    """Probe a link without downloading it: returns (provider, kind, final_url)."""
    try:
        resp, body, final = await safe_request("GET", url, headers={"Range": "bytes=0-1023"}, read_limit=1024)
    except UnsafeURL as e:
        raise ResolveError(str(e), "blocked")
    except Exception:
        raise ResolveError("The server could not be reached", "unreachable")

    if resp.status_code in (401, 403):
        raise ResolveError("This video requires authorization and cannot be played here", "forbidden")
    if resp.status_code in (404, 410):
        raise ResolveError("This link is unavailable or has expired", "expired")
    if resp.status_code >= 400:
        raise ResolveError(f"The host responded with an error ({resp.status_code})", "unreachable")

    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
    if ctype in MIME_MAP:
        prov, kind = MIME_MAP[ctype]
        return prov, kind, final
    head = body[:512].lstrip()
    if head.startswith(b"#EXTM3U"):
        return "hls", "hls", final
    if b"<MPD" in body[:1024]:
        return "dash", "dash", final
    if body[4:8] == b"ftyp":
        return "mp4", "native", final
    if body[:4] == b"\x1a\x45\xdf\xa3":
        return "webm", "native", final
    raise ResolveError("This link is not a supported video stream", "unsupported")


async def _savefiles(url: str) -> Playback:
    """Resolve via SaveFiles' official API. Endpoint shape comes from env (see README)."""
    import httpx

    if not (settings.savefiles_api_base and settings.savefiles_api_key and settings.savefiles_info_path):
        raise ResolveError("SaveFiles playback is not configured by the administrator", "unconfigured")
    code = urlsplit(url).path.strip("/").split("/")[-1]
    code = re.sub(r"\.html?$", "", code)
    if not re.fullmatch(r"[A-Za-z0-9_-]{4,64}", code):
        raise ResolveError("This SaveFiles link looks invalid", "unsupported")

    path = settings.savefiles_info_path.replace("{code}", code)
    api_url = settings.savefiles_api_base + path
    headers, params = {"Accept": "application/json"}, {}
    mode = settings.savefiles_auth_mode
    if mode == "bearer":
        headers["Authorization"] = f"Bearer {settings.savefiles_api_key}"
    elif mode == "header":
        headers[settings.savefiles_key_param] = settings.savefiles_api_key
    else:
        params[settings.savefiles_key_param] = settings.savefiles_api_key
    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            r = await client.get(api_url, headers=headers, params=params)
    except Exception:
        raise ResolveError("SaveFiles could not be reached", "unreachable")
    if r.status_code in (404, 410):
        raise ResolveError("This SaveFiles link is unavailable or has expired", "expired")
    if r.status_code in (401, 403):
        raise ResolveError("This SaveFiles video is not available for streaming", "forbidden")
    if r.status_code >= 400:
        raise ResolveError("SaveFiles returned an error", "unreachable")
    try:
        data = r.json()
    except ValueError:
        raise ResolveError("SaveFiles returned an unexpected response", "unreachable")

    def pick(fields: str):
        # search the response (and a nested "result"/"data") for the first matching key
        layers = [data] + [data[k] for k in ("result", "data") if isinstance(data.get(k), (dict, list))]
        for layer in layers:
            if isinstance(layer, list) and layer:
                layer = layer[0]
            if isinstance(layer, dict):
                for f in fields.split(","):
                    v = layer.get(f.strip())
                    if v not in (None, "", []):
                        return v
        return None

    stream = pick(settings.savefiles_field_stream)
    if not isinstance(stream, str):
        raise ResolveError("This SaveFiles video is not available for streaming", "forbidden")
    try:
        await validate_url(stream)
    except UnsafeURL as e:
        raise ResolveError(str(e), "blocked")
    prov, kind = EXT_MAP.get(_ext(stream), ("mp4", "native"))
    dur = pick(settings.savefiles_field_duration)
    try:
        dur = float(dur or 0)
    except (TypeError, ValueError):
        dur = 0
    return Playback("savefiles", kind, stream, url, str(pick(settings.savefiles_field_title) or _title_from_url(url)),
                    str(pick(settings.savefiles_field_thumb) or ""), dur,
                    stream.startswith("http://"))


def _ext(url: str) -> str:
    m = re.search(r"(\.[a-z0-9]{2,4})$", urlsplit(url).path.lower())
    return m.group(1) if m else ""


async def _oembed(endpoint: str, url: str) -> dict:
    import httpx
    try:
        async with httpx.AsyncClient(timeout=6, trust_env=False) as c:
            r = await c.get(endpoint, params={"url": url, "format": "json"})
            return r.json() if r.status_code == 200 else {}
    except Exception:
        return {}


async def resolve(url: str, enabled: dict[str, bool]) -> Playback:
    try:
        url, _, _ = await validate_url(url)
    except UnsafeURL as e:
        raise ResolveError(str(e), "blocked")

    provider = detect_provider(url)

    def check(p: str):
        if not enabled.get(p, True):
            raise ResolveError(f"{PROVIDERS.get(p, p)} playback is currently disabled", "disabled")

    if provider == "savefiles":
        check("savefiles")
        return await _savefiles(url)

    if provider == "youtube":
        check("youtube")
        vid = _youtube_id(url)
        if not vid or not re.fullmatch(r"[\w-]{6,15}", vid):
            raise ResolveError("This YouTube link looks invalid", "unsupported")
        meta = await _oembed("https://www.youtube.com/oembed", url)
        return Playback("youtube", "embed", f"https://www.youtube-nocookie.com/embed/{vid}?playsinline=1&rel=0&modestbranding=1",
                        url, meta.get("title", "YouTube video"), meta.get("thumbnail_url", f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"))

    if provider == "vimeo":
        check("vimeo")
        vid = _vimeo_id(url)
        if not vid:
            raise ResolveError("This Vimeo link looks invalid", "unsupported")
        meta = await _oembed("https://vimeo.com/api/oembed.json", url)
        return Playback("vimeo", "embed", f"https://player.vimeo.com/video/{vid}?playsinline=1",
                        url, meta.get("title", "Vimeo video"), meta.get("thumbnail_url", ""), float(meta.get("duration") or 0))

    # Direct / adaptive streams: probe the link (headers + first KB only).
    prov, kind, final = await _probe(url)
    check(prov)
    return Playback(prov, kind, final, url, _title_from_url(final), "", 0, final.startswith("http://"))
