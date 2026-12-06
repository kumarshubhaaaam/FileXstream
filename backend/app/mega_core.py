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

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

API_URL = "https://g.api.mega.co.nz/cs"
FIRST_CHUNK = 512 * 1024   # small first request -> fast start
CHUNK = 1024 * 1024
CONCURRENCY = 4

# /file/<id>#<key>   or legacy   /#!<id>!<key>     (id = 8 chars, key = 43 chars of base64url = 32 bytes)
LINK_RE = re.compile(r"^https?://(?:www\.)?mega\.(?:nz|io|co\.nz)/(?:file/([\w-]{8})#|#!([\w-]{8})!)([\w-]{43})(?![\w-])", re.I)
FOLDER_RE = re.compile(r"^https?://(?:www\.)?mega\.(?:nz|io|co\.nz)/(?:folder/|#F!)", re.I)

MIME = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4", ".webm": "video/webm", ".mkv": "video/x-matroska"}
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
        raise MegaError("Mega folder links aren't supported. Open the folder and paste a single file's link", "unsupported")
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


async def api_call(client, cmd: dict) -> dict:
    last: MegaError | None = None
    for attempt in range(4):
        try:
            r = await client.post(API_URL, params={"id": random.randint(1, 10**9)}, content=json.dumps([cmd]),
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
    return _fernet(secret).encrypt(json.dumps({"l": link.normalized, "m": mime}).encode()).decode()


def open_token(secret: str, token: str, ttl: int = 8 * 3600) -> tuple[MegaLink, str]:
    try:
        d = json.loads(_fernet(secret).decrypt(token.encode(), ttl=ttl))
        return parse_link(d["l"]), str(d.get("m") or "video/mp4")
    except (InvalidToken, ValueError, KeyError, TypeError):
        raise MegaError("This stream link expired. Reopen the video", "expired")
