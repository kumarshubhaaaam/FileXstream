"""Server-side Mega relay: FALLBACK ONLY, for clients that cannot run the service worker (e.g. iOS Telegram).

The normal path never touches this file: the browser fetches ciphertext from Mega and decrypts it locally
(frontend/public/mega-sw.js), so your server pays no bandwidth. The URL carries an encrypted, expiring token minted
by /api/resolve, because <video src> cannot send the Telegram auth header.
"""
import time

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from . import mega_core as mc
from .config import settings
from .security import rate_limit

router = APIRouter()
_client: httpx.AsyncClient | None = None
_up: dict[str, tuple[float, mc.Upstream]] = {}


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(25, connect=8), trust_env=False,
                                    limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
                                    headers={"User-Agent": "FileXStream/1.0"})
    return _client


def _upstream(link: mc.MegaLink) -> mc.Upstream:
    now = time.monotonic()
    hit = _up.get(link.id)
    if hit and now - hit[0] < 1800 and hit[1].link == link:
        return hit[1]
    if len(_up) > 64:
        _up.clear()
    up = mc.Upstream(_http(), link)
    _up[link.id] = (now, up)
    return up


@router.api_route("/api/mega/stream/{token}", methods=["GET", "HEAD"], dependencies=[rate_limit("mega-stream", 600)])
async def mega_stream(token: str, request: Request):
    if not settings.mega_proxy:
        raise HTTPException(404)
    try:
        link, mime = mc.open_token(settings.secret_key, token)
    except mc.MegaError as e:
        raise HTTPException(403, e.message)
    up = _upstream(link)
    try:
        await up.ensure()
    except mc.MegaError as e:
        raise HTTPException(502, e.message)
    size = up.size
    if size <= 0:
        raise HTTPException(404, "Empty file")
    try:
        rng = mc.parse_range(request.headers.get("range"), size)
    except ValueError:
        return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
    start, end = rng or (0, size - 1)
    headers = {"Accept-Ranges": "bytes", "Content-Type": mime, "Content-Length": str(end - start + 1), "Cache-Control": "no-store"}
    if rng:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    status = 206 if rng else 200
    if request.method == "HEAD":
        return Response(status_code=status, headers=headers)
    return StreamingResponse(mc.stream_range(up.fetch, link, start, end), status_code=status, headers=headers)
