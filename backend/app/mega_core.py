"""Mega.nz helpers: link parsing, key derivation, AES-CTR decryption at any offset, ranged streaming.

Mega files are end-to-end encrypted (AES-128-CTR) and the key lives in the link itself. The fast path never
touches this server: the browser (service worker, see frontend/public/mega-sw.js) fetches ciphertext ranges from
Mega and decrypts them locally. This module backs the *fallback* for clients without service workers (e.g. iOS
Telegram) and the link/metadata check done at resolve time.

No FastAPI, Mongo or httpx imports at module level, so everything here can be unit tested offline.
"""
import asyncio
import base64
import hashlib
import json
import random
import re
import time
from collections import deque
from dataclasses import dataclass
from urllib.parse import urlsplit  # noqa: F401  (kept for callers that inspect links)

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

API_URL = "https://g.api.mega.co.nz/cs"
FIRST_CHUNK = 512 * 1024   # small first request -> fast start
CHUNK = 1024 * 1024
CONCURRENCY = 4

# /file/<id>#<key>   or legacy   /#!<id>!<key>     (id = 8 chars, key = 43 chars of base64url = 32 bytes)
LINK_RE = re.compile(r"^https?://(?:www\.)?mega\.(?:nz|io|co\.nz)/(?:file/([\w-]{8})#|#!([\w-]{8})!)([\w-]{43})(?![\w-])", re.I)
FOLDER_RE = re.compile(r"^https?://(?:www\.)?mega\.(?:nz|io|co\.nz)/(?:folder/|#F!)", re.I)

FOLDER_LINK_RE = re.compile(
    r"^https?://(?:www\.)?mega\.(?:nz|io|co\.nz)/(?:folder/([\w-]{8})#|#F!([\w-]{8})!)([\w-]{22})(?![\w-])"
    r"(?:/folder/([\w-]{8})|/file/([\w-]{8}))?", re.I)

MIME = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska",
        ".avi": "video/x-msvideo", ".3gp": "video/3gpp", ".ogv": "video/ogg", ".ts": "video/mp2t", ".mpg": "video/mpeg",
        ".mpeg": "video/mpeg", ".flv": "video/x-flv", ".wmv": "video/x-ms-wmv"}
VIDEO_EXTS = frozenset(MIME)
IMAGE_MIME = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
              ".bmp": "image/bmp", ".avif": "image/avif"}
MAX_FOLDER_ITEMS = 400
NOT_VIDEO = {".zip", ".rar", ".7z", ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".txt", ".apk", ".exe", ".iso",
             ".mp3", ".flac", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".epub", ".torrent"}

_API_ERRORS = {  # Mega API numeric errors -> (message, code)
    -9: ("This Mega link doesn't exist or was removed", "expired"),
    -8: ("This Mega link has expired", "expired"),
    -16: ("This Mega link was taken down by Mega", "forbidden"),
    -11: ("This Mega file is private", "forbidden"),
    -14: ("The key in this Mega link is wrong or incomplete", "unsupported"),
    -17: ("Mega's download limit was reached for now. Try again in a few hours", "quota"),
    -3: ("Mega is busy right now, try again in a moment", "unreachable"),
    -4: ("Mega is busy right now, try again in a moment", "unreachable"),
    -18: ("Mega is temporarily unavailable, try again shortly", "unreachable"),
}


class MegaError(Exception):
    def __init__(self, message: str, code: str = "unsupported"):
        super().__init__(message)
        self.message = message
        self.code = code


# ------------------------------------------------------------------ keys / links
def b64d(s: str) -> bytes:
    s = s.strip().replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4))


def b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


@dataclass(frozen=True)
class MegaLink:
    id: str
    key: bytes  # 32 bytes
    folder: str = ""  # set for a file inside a folder link: id is then the node handle and API calls carry n=<folder>

    @property
    def aes_key(self) -> bytes:  # first 16 bytes XOR last 16 bytes
        return bytes(a ^ b for a, b in zip(self.key[:16], self.key[16:]))

    @property
    def nonce(self) -> bytes:  # CTR nonce: bytes 16..24 (counter part starts at 0)
        return self.key[16:24]

    @property
    def normalized(self) -> str:
        return f"https://mega.nz/file/{self.id}#{b64e(self.key)}"


def parse_link(url: str) -> MegaLink:
    url = (url or "").strip()
    if FOLDER_RE.match(url):
        raise MegaError("This is a Mega folder link, not a single file", "unsupported")
    m = LINK_RE.match(url)
    if not m:
        raise MegaError("This Mega link is incomplete. It must include the key after the # (or !) sign", "unsupported")
    key = b64d(m.group(3))
    if len(key) != 32:
        raise MegaError("This Mega link's key looks invalid", "unsupported")
    return MegaLink(m.group(1) or m.group(2), key)


def decrypt_attrs(at: str, aes_key: bytes) -> dict:
    """Mega attributes: AES-128-CBC, zero IV, plaintext `MEGA{"n":"name"}` zero padded."""
    raw = b64d(at)
    raw = raw[: len(raw) // 16 * 16]
    dec = Cipher(algorithms.AES(aes_key), modes.CBC(b"\0" * 16)).decryptor()
    txt = dec.update(raw) + dec.finalize()
    if not txt.startswith(b"MEGA"):
        raise MegaError("The key in this Mega link is wrong", "unsupported")
    try:
        return json.loads(txt[4:].rstrip(b"\0").decode("utf-8", "replace"))
    except ValueError:
        raise MegaError("Could not read this Mega file's details", "unsupported")


def counter_block(nonce: bytes, block: int) -> bytes:
    return nonce + block.to_bytes(8, "big")


def decrypt_at(link: MegaLink, offset: int, data: bytes) -> bytes:
    """Decrypt ciphertext that starts at byte `offset` of the file (offset must be a multiple of 16)."""
    if offset % 16:
        raise ValueError("offset must be 16-byte aligned")
    d = Cipher(algorithms.AES(link.aes_key), modes.CTR(counter_block(link.nonce, offset // 16))).decryptor()
    return d.update(data)


def ext_of(name: str) -> str:
    i = name.rfind(".")
    return name[i:].lower() if i >= 0 else ""


def mime_for(name: str) -> str:
    return MIME.get(ext_of(name), "video/mp4")


# ------------------------------------------------------------------ Mega API (client = httpx.AsyncClient-like)
def _check_dl_host(url: str) -> str:
    url = re.sub(r"^http://", "https://", url)
    m = re.match(r"^https://([\w.-]+)/", url)
    if not m or not (m.group(1).endswith(".mega.co.nz") or m.group(1).endswith(".mega.nz")):
        raise MegaError("Mega returned an unexpected download address", "unreachable")
    return url.rstrip("/")


async def api_call(client, cmd: dict, folder: str = "") -> dict:
    last: MegaError | None = None
    params = {"id": random.randint(1, 10**9)}
    if folder:
        params["n"] = folder  # folder-link context: lets Mega authorise requests about nodes inside that folder
    for attempt in range(4):
        try:
            r = await client.post(API_URL, params=params, content=json.dumps([cmd]),
                                  headers={"Content-Type": "text/plain;charset=UTF-8"})
            if r.status_code >= 500:
                raise MegaError("Mega is temporarily unavailable, try again shortly", "unreachable")
            data = r.json()
        except MegaError as e:
            last = e
            data = None
        except Exception:
            last = MegaError("Mega could not be reached", "unreachable")
            data = None
        if data is not None:
            item = data[0] if isinstance(data, list) and data else data
            if not isinstance(item, int):
                return item
            msg, code = _API_ERRORS.get(item, (f"Mega returned error {item}", "unreachable"))
            last = MegaError(msg, code)
            if item not in (-3, -4, -18):
                raise last
        await asyncio.sleep(0.4 * (2 ** attempt))
    raise last or MegaError("Mega could not be reached", "unreachable")


async def file_info(client, link: MegaLink) -> dict:
    """Name and size of a public file (no download URL is requested, so nothing is IP-bound)."""
    j = await api_call(client, {"a": "g", "p": link.id})
    attrs = decrypt_attrs(j.get("at", ""), link.aes_key)
    return {"name": str(attrs.get("n", "")), "size": int(j.get("s", 0))}


async def download_url(client, link: MegaLink) -> tuple[str, int]:
    if link.folder:
        j = await api_call(client, {"a": "g", "g": 1, "ssl": 1, "n": link.id}, link.folder)
    else:
        j = await api_call(client, {"a": "g", "g": 1, "ssl": 1, "p": link.id})
    g = j.get("g")
    if not isinstance(g, str) or not g:
        raise MegaError("Mega did not return a download address", "unreachable")
    return _check_dl_host(g), int(j.get("s", 0))


class Upstream:
    """Ranged, retrying reader of the *encrypted* bytes of one Mega file (the URL is bound to this server's IP)."""

    TTL = 20 * 60

    def __init__(self, client, link: MegaLink):
        self.client, self.link = client, link
        self.url: str | None = None
        self.size = 0
        self.at = 0.0
        self.end_adj = 0  # 0: Mega's /start-end is inclusive (expected). 1: auto-adjusted if it turns out exclusive
        self._lock = asyncio.Lock()

    async def ensure(self, force: bool = False) -> None:
        async with self._lock:
            if force or not self.url or time.monotonic() - self.at > self.TTL:
                self.url, self.size = await download_url(self.client, self.link)
                self.at = time.monotonic()

    async def fetch(self, s: int, e: int) -> bytes:
        want = e - s + 1
        last: MegaError = MegaError("Mega could not be reached", "unreachable")
        for attempt in range(5):
            try:
                await self.ensure()
                r = await self.client.get(f"{self.url}/{s}-{e + self.end_adj}")
            except MegaError as err:
                if err.code in ("quota", "expired", "forbidden"):
                    raise
                last = err
            except Exception:
                last = MegaError("Mega could not be reached", "unreachable")
            else:
                if r.status_code in (403, 404, 410):
                    self.url = None  # expired / IP-bound URL: ask Mega for a fresh one
                    last = MegaError("The Mega download link expired", "expired")
                elif r.status_code == 509:
                    raise MegaError(_API_ERRORS[-17][0], "quota")
                elif r.status_code >= 400:
                    last = MegaError(f"Mega responded with an error ({r.status_code})", "unreachable")
                else:
                    body = r.content
                    if len(body) == want - 1 and self.end_adj == 0 and want > 1:
                        self.end_adj = 1  # end was exclusive: widen and retry at once
                        continue
                    if len(body) >= want:
                        return body[:want]
                    last = MegaError("Mega returned a short read", "unreachable")
            await asyncio.sleep(0.25 * (2 ** attempt))
        raise last


# ------------------------------------------------------------------ streaming
def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """None = no (usable) Range header -> whole file. ValueError = unsatisfiable (416)."""
    if not header or not header.startswith("bytes=") or "," in header:
        return None
    a, _, b = header[6:].strip().partition("-")
    try:
        if a == "":
            n = int(b)
            if n <= 0:
                raise ValueError
            start, end = max(0, size - n), size - 1
        else:
            start = int(a)
            end = int(b) if b else size - 1
    except ValueError:
        raise ValueError("bad range")
    end = min(end, size - 1)
    if start < 0 or start > end or start >= size:
        raise ValueError("unsatisfiable")
    return start, end


async def stream_range(fetch, link: MegaLink, start: int, end: int, conc: int = CONCURRENCY,
                       first: int = FIRST_CHUNK, chunk: int = CHUNK):
    """Yield decrypted bytes of [start, end] (inclusive). `fetch(s, e)` returns the encrypted bytes of that range.

    Up to `conc` chunks are downloaded in parallel but delivered in order, so a slow chunk never reorders data.
    """
    off = start - start % 16
    skip = start - off
    pending: deque[asyncio.Future] = deque()
    nxt = off
    is_first = True

    async def job(s: int, e: int) -> bytes:
        return decrypt_at(link, s, await fetch(s, e))

    def launch() -> None:
        nonlocal nxt, is_first
        while len(pending) < conc and nxt <= end:
            n = first if is_first else chunk
            is_first = False
            e = min(nxt + n - 1, end)
            pending.append(asyncio.ensure_future(job(nxt, e)))
            nxt = e + 1

    try:
        launch()
        while pending:
            data = await pending.popleft()
            launch()
            if skip:
                data, skip = data[skip:], 0
            yield data
    finally:  # client disconnected / seeked away: stop downloading what nobody will read
        for t in pending:
            t.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)


# ------------------------------------------------------------------ fallback stream tokens
def _fernet(secret: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"filexstrem-mega|" + secret.encode()).digest()))


def make_token(secret: str, link: MegaLink, mime: str) -> str:
    """Opaque, encrypted, expiring token: keeps the Mega key out of access logs."""
    d: dict = {"m": mime}
    if link.folder:
        d.update(f=link.folder, i=link.id, k=b64e(link.key))
    else:
        d["l"] = link.normalized
    return _fernet(secret).encrypt(json.dumps(d).encode()).decode()


def open_token(secret: str, token: str, ttl: int = 8 * 3600) -> tuple[MegaLink, str]:
    try:
        d = json.loads(_fernet(secret).decrypt(token.encode(), ttl=ttl))
        mime = str(d.get("m") or "video/mp4")
        if d.get("f"):
            key = b64d(d["k"])
            if len(key) != 32:
                raise ValueError("key")
            return MegaLink(str(d["i"]), key, str(d["f"])), mime
        return parse_link(d["l"]), mime
    except (InvalidToken, ValueError, KeyError, TypeError, MegaError):
        raise MegaError("This stream link expired. Reopen the video", "expired")


# ------------------------------------------------------------------ folders
# A folder link carries a 16-byte folder key. Every node inside has its own key, encrypted with the folder key
# (AES-ECB, as Mega does it); names are encrypted with the node key. Listing needs no download URL, so nothing is
# IP-bound: the server only reads the listing and hands the per-file keys to the player, which then streams and
# decrypts each file in the user's browser exactly like a single-file link.
@dataclass(frozen=True)
class MegaFolder:
    id: str
    key: bytes          # 16 bytes
    file: str = ""      # .../file/<handle>: open this file first
    sub: str = ""       # .../folder/<handle>: show only this sub-folder

    @property
    def normalized(self) -> str:
        return f"https://mega.nz/folder/{self.id}#{b64e(self.key)}"

    def file_url(self, node_id: str) -> str:
        return f"{self.normalized}/file/{node_id}"


def is_folder_url(url: str) -> bool:
    return bool(FOLDER_RE.match((url or "").strip()))


def parse_folder_link(url: str) -> MegaFolder:
    m = FOLDER_LINK_RE.match((url or "").strip())
    if not m:
        raise MegaError("This Mega folder link is incomplete. It must include the key after the # (or !) sign", "unsupported")
    try:
        key = b64d(m.group(3))
    except ValueError:
        key = b""
    if len(key) != 16:
        raise MegaError("This Mega folder link's key looks invalid", "unsupported")
    return MegaFolder(m.group(1) or m.group(2), key, m.group(5) or "", m.group(4) or "")


def node_aes_key(key: bytes) -> bytes:
    """Files carry a 32-byte key (folded to the AES key like a file link), folders a plain 16-byte one."""
    return bytes(a ^ b for a, b in zip(key[:16], key[16:])) if len(key) == 32 else key


def node_nonce(key: bytes) -> bytes:
    return key[16:24]


@dataclass(frozen=True)
class MegaNode:
    id: str
    parent: str
    is_dir: bool
    name: str
    size: int
    key: bytes
    fa: str = ""


def _ecb_decrypt(key16: bytes, data: bytes) -> bytes:
    d = Cipher(algorithms.AES(key16), modes.ECB()).decryptor()
    return d.update(data) + d.finalize()


def read_node(folder_key: bytes, raw: dict) -> MegaNode | None:
    """Decrypt one node of a folder listing. None when it is not a file/folder or cannot be decrypted."""
    t = raw.get("t")
    if t not in (0, 1) or not isinstance(raw.get("h"), str):
        return None
    want = 32 if t == 0 else 16
    for part in str(raw.get("k") or "").split("/"):  # "<owner>:<key>" (several owners are separated by "/")
        enc = part.rpartition(":")[2]
        try:
            blob = b64d(enc) if enc else b""
        except ValueError:
            continue
        if len(blob) != want:
            continue
        key = _ecb_decrypt(folder_key, blob)
        try:
            attrs = decrypt_attrs(str(raw.get("a") or ""), node_aes_key(key))
        except MegaError:
            continue
        name = str(attrs.get("n", "")).replace("\0", "").strip()[:200]
        try:
            size = int(raw.get("s") or 0)
        except (TypeError, ValueError):
            size = 0
        return MegaNode(raw["h"], str(raw.get("p") or ""), t == 1, name or ("Folder" if t == 1 else "File"), size, key,
                        str(raw.get("fa") or ""))
    return None


_THUMB_RE = re.compile(r"(?:^|[:/])0\*([\w-]{8,16})")


def thumb_handle(fa: str) -> str:
    """File attribute string looks like "<n>:0*<thumb>/1*<preview>"; type 0 is the small thumbnail."""
    m = _THUMB_RE.search(fa or "")
    return m.group(1) if m else ""


def _natural(s: str) -> list:
    return [(0, int(t)) if t.isdigit() else (1, t.lower()) for t in re.split(r"(\d+)", s) if t]


def kind_of(name: str) -> str:
    e = ext_of(name)
    return "video" if e in VIDEO_EXTS else "image" if e in IMAGE_MIME else ""


async def list_folder(client, folder: MegaFolder) -> dict:
    """Raw recursive listing of the folder (one API call; not tied to anyone's IP)."""
    return await api_call(client, {"a": "f", "c": 1, "ca": 1, "r": 1}, folder.id)


def build_playlist(folder: MegaFolder, listing: dict, limit: int = MAX_FOLDER_ITEMS) -> dict:
    """Turn a raw listing into {title, items, videos, images, total, truncated}. Pure function (unit tested)."""
    raws = listing.get("f") if isinstance(listing, dict) else None
    raws = raws if isinstance(raws, list) else []
    nodes: dict[str, MegaNode] = {}
    for raw in raws:
        if isinstance(raw, dict):
            n = read_node(folder.key, raw)
            if n:
                nodes[n.id] = n
    if raws and not nodes:
        raise MegaError("The key in this Mega folder link is wrong or incomplete", "unsupported")

    base = nodes.get(folder.sub) if folder.sub else None
    base_id = base.id if base else folder.id
    title = (base or nodes.get(folder.id) or MegaNode("", "", True, "Mega folder", 0, b"")).name

    def parents(n: MegaNode):
        cur, depth = nodes.get(n.parent), 0
        while cur is not None and depth < 64:
            yield cur
            cur = nodes.get(cur.parent)
            depth += 1

    items = []
    for n in nodes.values():
        if n.is_dir or len(n.key) != 32:
            continue
        kind = kind_of(n.name)
        if not kind:
            continue
        chain = list(parents(n))
        if base_id != folder.id and all(p.id != base_id for p in chain):
            continue
        names: list[str] = []
        for p in chain:  # nearest parent first; stop at the folder being shown
            if p.id == base_id:
                break
            names.append(p.name)
        path = " / ".join(reversed(names))
        e = ext_of(n.name)
        items.append({
            "id": n.id, "name": n.name, "path": path, "type": kind, "size": n.size,
            "mime": MIME.get(e, "video/mp4") if kind == "video" else IMAGE_MIME[e],
            "nk": b64e(n.key), "th": thumb_handle(n.fa),
        })
    items.sort(key=lambda it: (_natural(it["path"]), _natural(it["name"])))
    total = len(items)
    kept = items[:limit]
    for it in kept:
        it["url"] = folder.file_url(it["id"])
    return {"title": title, "items": kept, "total": total, "truncated": total > len(kept),
            "videos": sum(1 for i in items if i["type"] == "video"), "images": sum(1 for i in items if i["type"] == "image")}
