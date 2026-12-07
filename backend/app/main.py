import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from aiogram.types import Update
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import admin, admin_ads, admin_catalog, admin_savefiles, ads_core, ads_postback, api, catalog, discover, mega_stream
from .bot import configure_menu_button, dp, get_bot
from .config import settings
from .db import ensure_indexes, ping
from .settings_store import get_settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("filexstrem")
STATIC = Path(__file__).resolve().parent.parent / "static"

from . import hdplay4u as _hd
from .external_embed import allowed_origins

_FRAMES = " ".join(["https://www.youtube-nocookie.com", "https://player.vimeo.com", *_hd.embed_origins(), *allowed_origins()])  # + the configured HDPlay4u embed host(s)

CSP = "; ".join([
    "default-src 'self'",
    "script-src 'self' https://telegram.org",
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob: https:",  # blob: = decrypted Mega thumbnails/images
    "media-src 'self' blob: https:",
    "connect-src 'self' blob: https:",
    f"frame-src {_FRAMES}",
    "worker-src 'self' blob:",
    "font-src 'self' data:",
    "frame-ancestors https://web.telegram.org https://webk.telegram.org https://webz.telegram.org https://*.telegram.org",
    "base-uri 'none'", "object-src 'none'",
])

# The YouTube / Vimeo embeds need fullscreen (and autoplay / PiP) delegated to them, or their own fullscreen button does nothing.
_EMBEDS = " ".join(f'"{o}"' for o in ["https://www.youtube-nocookie.com", "https://player.vimeo.com", *_hd.embed_origins(), *allowed_origins()])
PERMISSIONS_POLICY = ", ".join(f"{f}=(self {_EMBEDS})" for f in ("autoplay", "fullscreen", "picture-in-picture"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not settings.secret_key or len(settings.secret_key) < 16:
        raise RuntimeError("SECRET_KEY must be set (16+ chars)")
    await ensure_indexes()
    poll_task = None
    if settings.bot_token and settings.bot_mode != "off":
        bot = get_bot()
        try:
            await configure_menu_button(bot)
        except Exception:
            log.exception("Could not configure the menu button (check BOT_TOKEN / PUBLIC_URL)")
        if settings.bot_mode == "webhook":
            await bot.set_webhook(f"{settings.public_url}/telegram/webhook/{settings.webhook_secret}",
                                  secret_token=settings.webhook_secret, drop_pending_updates=True)
        else:
            await bot.delete_webhook(drop_pending_updates=True)
            poll_task = asyncio.create_task(dp.start_polling(bot, handle_signals=False))
    catalog_task = asyncio.create_task(catalog.scheduler())
    try:
        yield
    finally:
        catalog_task.cancel()
        await asyncio.gather(catalog_task, return_exceptions=True)
    if poll_task:
        poll_task.cancel()
    if settings.bot_token:
        await get_bot().session.close()


app = FastAPI(title="File XStream", lifespan=lifespan, docs_url=None if not settings.dev else "/docs", redoc_url=None)
app.include_router(api.router)
app.include_router(discover.router)
app.include_router(ads_postback.router)
app.include_router(mega_stream.router)
app.include_router(admin.router)
app.include_router(admin_savefiles.router)
app.include_router(admin_ads.router)
app.include_router(admin_catalog.router)


# Ad SDKs load scripts/frames from rotating third-party domains, so the Mini App page gets a wider CSP, but only
# while ads are switched on in the admin panel. /admin and the API keep the strict policy.
CSP_ADS = CSP.replace("script-src 'self' https://telegram.org", "script-src 'self' 'unsafe-inline' https:") \
             .replace(f"frame-src {_FRAMES}", "frame-src https:") \
             .replace("style-src 'self' 'unsafe-inline'", "style-src 'self' 'unsafe-inline' https:")


async def _csp_for(path: str) -> str:
    if path.startswith(("/api/", "/admin", "/assets/", "/healthz", "/telegram/")):
        return CSP
    try:
        return CSP_ADS if ads_core.public_view(await get_settings()) else CSP
    except Exception:
        return CSP


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = await _csp_for(request.url.path)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = PERMISSIONS_POLICY
    if request.url.path.startswith("/assets/"):
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif request.url.path == "/mega-sw.js":
        resp.headers["Cache-Control"] = "no-cache"  # the service worker must update promptly
    return resp


@app.post("/telegram/webhook/{secret}")
async def webhook(secret: str, request: Request):
    if settings.bot_mode != "webhook" or secret != settings.webhook_secret or \
            request.headers.get("x-telegram-bot-api-secret-token") != settings.webhook_secret:
        raise HTTPException(403)
    update = Update.model_validate(await request.json(), context={"bot": get_bot()})
    await dp.feed_update(get_bot(), update)
    return {"ok": True}


@app.get("/healthz")
async def healthz():
    ok = await ping()
    return JSONResponse({"ok": ok}, status_code=200 if ok else 503)


if (STATIC / "assets").exists():
    app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")


@app.get("/admin")
@app.get("/admin/")
async def admin_page():
    return FileResponse(STATIC / "admin.html", headers={"Cache-Control": "no-store"})


@app.get("/{path:path}")
async def spa(path: str):
    if path.startswith(("api/", "telegram/")):
        raise HTTPException(404)
    f = (STATIC / path).resolve()
    if path and f.is_file() and STATIC.resolve() in f.parents:
        return FileResponse(f)
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})
