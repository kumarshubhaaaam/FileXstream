"""Admin API for the SaveFiles integration. Never returns the API key (only a masked form)."""
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import savefiles
from .config import settings
from .savefiles_core import SFError
from .security import admin_required, rate_limit

router = APIRouter(prefix="/api/admin/savefiles", dependencies=[Depends(admin_required)])


def _fail(e: SFError) -> HTTPException:
    return HTTPException(422, {"message": e.message, "code": e.code})


class Moderation(BaseModel):
    require_approval: bool = True
    allow_unverified: bool = False
    require_public: bool = True
    block_premium_only: bool = True
    max_duration_s: int = Field(0, ge=0, le=86400)
    blocked_words: list[str] = Field(default_factory=list, max_length=50)


class ConfigIn(BaseModel):
    enabled: bool | None = None
    api_key: str | None = Field(None, max_length=256)
    clear_key: bool = False
    api_base: str | None = Field(None, max_length=300)
    info_path: str | None = Field(None, max_length=300)
    play_path: str | None = Field(None, max_length=300)
    mode: str | None = Field(None, pattern="^(auto|api|embed)$")
    embed_template: str | None = Field(None, max_length=300)
    auth_mode: str | None = Field(None, pattern="^(query|bearer|header)$")
    key_param: str | None = Field(None, max_length=60, pattern=r"^[A-Za-z0-9_-]+$")
    moderation: Moderation | None = None


@router.get("/config")
async def get_config():
    return savefiles.public_config(await savefiles.load_config(fresh=True))


@router.put("/config", dependencies=[rate_limit("sf-config", 30)])
async def put_config(b: ConfigIn):
    patch: dict = {"enabled": b.enabled, "auth_mode": b.auth_mode, "key_param": b.key_param, "mode": b.mode}
    if b.embed_template is not None and b.embed_template.strip():
        t = b.embed_template.strip()
        u = urlsplit(t.replace("{code}", "x"))
        if u.scheme != "https" or "{code}" not in t:
            raise HTTPException(422, "Embed template must be an https:// URL containing {code}")
        if (u.hostname or "").lower() not in settings.savefiles_embed_hosts:
            raise HTTPException(422, f"Host {u.hostname} is not allowed. Add it to SAVEFILES_EMBED_HOSTS first")
        patch["embed_template"] = t
    if b.api_base is not None and b.api_base.strip():
        u = urlsplit(b.api_base.strip())
        if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise HTTPException(422, "API base must be a plain https:// URL")
        patch["api_base"] = b.api_base.strip().rstrip("/")
    for name in ("info_path", "play_path"):
        v = getattr(b, name)
        if v is not None and v.strip():
            v = v.strip()
            if not v.startswith("/") or "{code}" not in v:
                raise HTTPException(422, f"{name} must start with / and contain {{code}}")
            patch[name] = v
    if b.moderation is not None:
        patch["moderation"] = {**b.moderation.model_dump(),
                               "blocked_words": [w.strip().lower() for w in b.moderation.blocked_words if w.strip()]}
    key = b.api_key.strip() if b.api_key else None
    if b.clear_key and key:
        raise HTTPException(422, "Provide a new key or clear the saved one, not both")
    cfg = await savefiles.save_config(patch, new_key=key, clear_key=b.clear_key)
    return savefiles.public_config(cfg)


@router.post("/test", dependencies=[rate_limit("sf-test", 10)])
async def test():
    return await savefiles.test_connection()


@router.get("/logs")
async def logs(limit: int = 100):
    return await savefiles.list_logs(limit)


# ------------------------------------------------------------------ approved videos
class VideoIn(BaseModel):
    link: str = Field(max_length=2048)
    title: str = Field("", max_length=200)


@router.get("/videos")
async def videos():
    return await savefiles.list_videos()


@router.post("/videos", dependencies=[rate_limit("sf-video", 30)])
async def add_video(b: VideoIn):
    try:
        return await savefiles.add_video(b.link, b.title)
    except SFError as e:
        raise _fail(e)


class Approval(BaseModel):
    approved: bool


@router.put("/videos/{code}", dependencies=[rate_limit("sf-video", 30)])
async def approval(code: str, b: Approval):
    try:
        return await savefiles.set_approval(code, b.approved)
    except SFError as e:
        raise _fail(e)


@router.delete("/videos/{code}")
async def remove(code: str):
    await savefiles.delete_video(code)
    return {"ok": True}
