"""Admin API: SaveFiles API key. The key is never returned (masked only)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import savefiles
from .security import admin_required, rate_limit

router = APIRouter(prefix="/api/admin/savefiles", dependencies=[Depends(admin_required)])


class KeyIn(BaseModel):
    api_key: str | None = Field(None, max_length=256)
    clear_key: bool = False


@router.get("/config")
async def get_config():
    return await savefiles.public_config()


@router.put("/config", dependencies=[rate_limit("sf-config", 30)])
async def put_config(b: KeyIn):
    if b.api_key and b.clear_key:
        raise HTTPException(422, "Provide a new key or remove the saved one, not both")
    return await savefiles.save_key(b.api_key, b.clear_key)


@router.post("/test", dependencies=[rate_limit("sf-test", 10)])
async def test():
    return await savefiles.test_connection()
