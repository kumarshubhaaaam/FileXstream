"""Provider detection and resolution into a playback descriptor.

The browser plays media directly from the source (no server proxying), so server
bandwidth stays near zero. The server only validates the link and, where a provider
offers an official API, fetches metadata and an authorized playback URL.
"""
import re
from dataclasses import dataclass, asdict, field
from urllib.parse import parse_qs, urlsplit

from .config import settings
from .external_embed import is_allowed
from .ssrf import UnsafeURL, safe_request, validate_url

PROVIDERS = {
    "mp4": "Direct MP4",
    "webm": "WebM",
    "mkv": "Direct MKV",
    "external_embed": "Authorized external player",
    "hls": "HLS (.m3u8)",
    "dash": "MPEG-DASH (.mpd)",
    "savefiles": "SaveFiles",
    "mega": "Mega",
    "youtube": "YouTube",
    "vimeo": "Vimeo",
    "hdplay4u": "HDPlay4u",
}

MIME_MAP = {
    "video/mp4": ("mp4", "native"),
    "video/webm": ("webm", "native"),
    "video/x-matroska": ("mkv", "native"),
    "video/matroska": ("mkv", "native"),
    "application/vnd.apple.mpegurl": ("hls", "hls"),
    "application/x-mpegurl": ("hls", "hls"),
    "audio/mpegurl": ("hls", "hls"),
    "application/dash+xml": ("dash", "dash"),
}
EXT_MAP = {".mp4": ("mp4", "native"), ".m4v": ("mp4", "native"), ".webm": ("webm", "native"), ".mkv": ("mkv", "native"),
           ".m3u8": ("hls", "hls"), ".mpd": ("dash", "dash")}


class ResolveError(Exception):
    def __init__(self, message: str, code: str = "unsupported", provider: str = ""):
        super().__init__(message)
        self.code = code
        self.provider = provider  # lets failure stats be attributed to the provider that failed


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
    proxy: str = ""  # mega only: server-side fallback stream URL for clients without service workers
    mime: str = ""   # mega only: content type for the stream
    # Mega folder ("playlist") only: every video/image inside, the folder handle the player needs to stream them,
    # and (when the link pointed at one file) which file to open first.
    items: list = field(default_factory=list)
    folder_id: str = ""
    start: str = ""
    videos: int = 0
    images: int = 0
    total: int = 0
    truncated: bool = False

    def dict(self) -> dict:
        return asdict(self)


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


MEGA_HOSTS = ("mega.nz", "www.mega.nz", "mega.io", "www.mega.io", "mega.co.nz", "www.mega.co.nz")


def detect_provider(url: str) -> str | None:
    host = _host(url)
    path = urlsplit(url).path.lower()
    if host in MEGA_HOSTS:
        return "mega"
    if host in settings.savefiles_hosts:
        return "savefiles"
    if host in (h.lower() for h in settings.hdplay4u_hosts):
        return "hdplay4u"
    if host in ("youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "www.youtube-nocookie.com"):
        return "youtube"
    if host in ("vimeo.com", "www.vimeo.com", "player.vimeo.com"):
        return "vimeo"
    for ext, (prov, _) in EXT_MAP.items():
        if path.endswith(ext):
            return prov
    if is_allowed(url):
        return "external_embed"
    return None


def _title_from_url(url: str) -> str:
    name = urlsplit(url).path.rstrip("/").split("/")[-1]
    name = re.sub(r"\.(mp4|m4v|webm|mkv|m3u8|mpd)$", "", name, flags=re.I)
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
        # Both WebM and Matroska use EBML; distinguish by DocType.
        doctype = re.search(rb"\x42\x82\x84webm|\x42\x82\x88matroska", body[:1024])
        if doctype:
            return ("webm" if doctype.group().endswith(b"webm") else "mkv"), "native", final
        ext = EXT_MAP.get("." + urlsplit(final).path.rsplit(".", 1)[-1].lower())
        if ext and ext[0] in ("mkv", "webm"):
            return ext[0], ext[1], final
        raise ResolveError("Unidentified EBML video container", "unsupported")
    raise ResolveError("This link is not a supported video stream", "unsupported")


async def _savefiles(url: str) -> Playback:
    from . import savefiles
    from .savefiles_core import SFError

    try:
        return await savefiles.resolve_playback(url)
    except SFError as e:
        raise ResolveError(e.message, e.code)


async def _hdplay4u(url: str) -> Playback:
    from . import hdplay4u
    from .hdplay4u_core import HDError

    try:
        return await hdplay4u.resolve_playback(url)
    except HDError as e:
        raise ResolveError(e.message, e.code, "hdplay4u")


async def _mega_folder(url: str) -> Playback:
    """Mega folder link: list every video and image inside (one API call, nothing IP-bound). Each file is then
    streamed + decrypted by the player exactly like a single-file link, so the whole folder costs one resolve."""
    import httpx
    from . import mega_core as mc

    try:
        folder = mc.parse_folder_link(url)
        async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=8), trust_env=False) as c:
            listing = await mc.list_folder(c, folder)
        pl = mc.build_playlist(folder, listing)
    except mc.MegaError as e:
        raise ResolveError(e.message, e.code)
    if not pl["items"]:
        raise ResolveError("This Mega folder has no videos or images", "unsupported")
    if settings.mega_proxy:  # server relay for clients without service workers (iOS Telegram); same token scheme as files
        for it in pl["items"]:
            link = mc.MegaLink(it["id"], mc.b64d(it["nk"]), folder.id)
            it["proxy"] = f"/api/mega/stream/{mc.make_token(settings.secret_key, link, it['mime'])}"
    start = folder.file if any(i["id"] == folder.file for i in pl["items"]) else ""
    return Playback("mega", "playlist", folder.normalized, url, pl["title"], items=pl["items"], folder_id=folder.id,
                    start=start, videos=pl["videos"], images=pl["images"], total=pl["total"], truncated=pl["truncated"])


async def _mega(url: str) -> Playback:
    """Mega file link. The key never leaves the link: the player streams + decrypts straight from Mega.

    Here we only validate the link and read the file name (info call, no download URL, nothing IP-bound)."""
    import logging
    from . import mega_core as mc

    if mc.is_folder_url(url):
        return await _mega_folder(url)
    try:
        link = mc.parse_link(url)
    except mc.MegaError as e:
        raise ResolveError(e.message, e.code)
    title, mime = "", "video/mp4"
    try:
        import httpx
        async with httpx.AsyncClient(timeout=8, trust_env=False) as c:
            info = await mc.file_info(c, link)
        title = info["name"]
        if mc.ext_of(title) in mc.NOT_VIDEO:
            raise ResolveError("This Mega file isn't a video", "unsupported")
        mime = mc.mime_for(title)
    except mc.MegaError as e:
        if e.code in ("expired", "forbidden", "unsupported"):
            raise ResolveError(e.message, e.code)
        logging.getLogger("filexstrem").warning("mega info check skipped: %s", e.message)  # busy/unreachable: let the player try
    proxy = f"/api/mega/stream/{mc.make_token(settings.secret_key, link, mime)}" if settings.mega_proxy else ""
    return Playback("mega", "native", link.normalized, url, title or "Mega video", "", 0, False, proxy=proxy, mime=mime)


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

    if provider == "hdplay4u":
        check("hdplay4u")
        return await _hdplay4u(url)

    if provider == "mega":
        check("mega")
        return await _mega(url)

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

    if provider == "external_embed":
        check("external_embed")
        return Playback("external_embed", "embed", url, url, "External player · " + _host(url))

    # Direct / adaptive streams: probe the link (headers + first KB only).
    prov, kind, final = await _probe(url)
    check(prov)
    return Playback(prov, kind, final, url, _title_from_url(final), "", 0, final.startswith("http://"))
