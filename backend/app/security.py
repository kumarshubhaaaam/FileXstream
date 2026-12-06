"""Telegram initData validation, admin tokens and rate limiting."""
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from urllib.parse import parse_qsl

from fastapi import Depends, Header, HTTPException, Request

from .config import settings
from .db import get_db


# ---------------------------------------------------------------- Telegram auth
def validate_init_data(init_data: str) -> dict:
    """Validate Telegram WebApp initData per the official algorithm and return the user dict."""
    if not init_data or not settings.bot_token:
        raise HTTPException(401, "Missing Telegram authentication")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        raise HTTPException(401, "Malformed initData")
    data = dict(pairs)
    received_hash = data.pop("hash", None)
    if not received_hash:
        raise HTTPException(401, "Missing hash")
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", settings.bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        raise HTTPException(401, "Invalid Telegram signature")
    try:
        auth_date = int(data.get("auth_date", "0"))
    except ValueError:
        raise HTTPException(401, "Invalid auth_date")
    if time.time() - auth_date > settings.init_data_max_age:
        raise HTTPException(401, "Session expired, reopen the app")
    try:
        user = json.loads(data.get("user", ""))
    except json.JSONDecodeError:
        raise HTTPException(401, "Missing user")
    if not isinstance(user, dict) or "id" not in user:
        raise HTTPException(401, "Missing user")
    return user


async def current_user(request: Request, authorization: str = Header(default="")) -> dict:
    """Authenticate the caller, upsert them in MongoDB and enforce bans."""
    if settings.dev and request.headers.get("x-dev-user"):
        tg = {"id": int(request.headers["x-dev-user"]), "first_name": "Developer", "username": "dev"}
    else:
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "tma":
            raise HTTPException(401, "Missing Telegram authentication")
        tg = validate_init_data(token)

    now = time.time()
    db = get_db()
    doc = await db.users.find_one_and_update(
        {"tg_id": tg["id"]},
        {
            "$set": {
                "first_name": tg.get("first_name", ""),
                "last_name": tg.get("last_name", ""),
                "username": tg.get("username", ""),
                "photo_url": tg.get("photo_url", ""),
                "language": tg.get("language_code", ""),
                "last_seen": now,
            },
            "$setOnInsert": {
                "tg_id": tg["id"],
                "created_at": now,
                "banned": False,
                "prefs": {"theme": "auto", "quality": "auto", "speed": 1.0, "autoplay": True},
            },
        },
        upsert=True,
        return_document=True,
    )
    if doc.get("banned"):
        raise HTTPException(403, "Your account has been suspended")
    return doc


# ---------------------------------------------------------------- Admin auth
def _sign(payload: str) -> str:
    return hmac.new(settings.secret_key.encode(), payload.encode(), hashlib.sha256).hexdigest()


def issue_admin_token() -> str:
    exp = int(time.time()) + settings.admin_token_ttl
    payload = f"{exp}.{secrets.token_hex(8)}"
    return f"{payload}.{_sign(payload)}"


def verify_admin_token(token: str) -> bool:
    try:
        exp, nonce, sig = token.split(".")
        if not hmac.compare_digest(_sign(f"{exp}.{nonce}"), sig):
            return False
        return int(exp) > time.time()
    except Exception:
        return False


async def admin_required(authorization: str = Header(default="")) -> None:
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not settings.secret_key or not verify_admin_token(token):
        raise HTTPException(401, "Admin authentication required")


# ---------------------------------------------------------------- Rate limiting
_hits: dict[str, deque] = defaultdict(deque)


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(bucket: str, limit: int, window: int = 60):
    """Sliding-window limiter keyed by bucket + client IP (per process)."""

    async def dep(request: Request) -> None:
        key = f"{bucket}:{client_ip(request)}"
        now = time.monotonic()
        q = _hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit:
            raise HTTPException(429, "Too many requests, slow down")
        q.append(now)
        if len(_hits) > 50000:  # crude memory guard
            for k in list(_hits)[:10000]:
                _hits.pop(k, None)

    return Depends(dep)
