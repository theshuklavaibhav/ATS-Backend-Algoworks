from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from app.api.analyses import router as analyses_router
from app.api.auth import router as auth_router
from app.api.health import router as health_router
from app.core.config import settings
from app.core.middleware import JWTAuthMiddleware
from app.db import engine
from app.services.keep_alive import start_keep_alive, stop_keep_alive
from app.services.startup import run_startup_sweep


def _patch_file_upload_schemas(obj: Any) -> None:
    if isinstance(obj, dict):
        if obj.get("contentMediaType") == "application/octet-stream":
            del obj["contentMediaType"]
            obj["format"] = "binary"
        if "anyOf" in obj and isinstance(obj["anyOf"], list):
            for item in obj["anyOf"]:
                _patch_file_upload_schemas(item)
            binary_items = [
                item
                for item in obj["anyOf"]
                if isinstance(item, dict) and item.get("format") == "binary"
            ]
            if binary_items:
                obj.clear()
                obj.update({"type": "string", "format": "binary"})
                return
        for val in obj.values():
            _patch_file_upload_schemas(val)
    elif isinstance(obj, list):
        for item in obj:
            _patch_file_upload_schemas(item)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await run_startup_sweep()
    keep_alive_task = start_keep_alive()
    try:
        yield
    finally:
        await stop_keep_alive(keep_alive_task)
        await engine.dispose()


app = FastAPI(
    title="ATS Score Checker API",
    version="0.1.0",
    lifespan=lifespan,
)


def custom_openapi() -> dict[str, Any]:
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        routes=app.routes,
    )
    _patch_file_upload_schemas(schema)
    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = custom_openapi  # type: ignore[method-assign]

app.add_middleware(JWTAuthMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health_router)
app.include_router(auth_router)
app.include_router(analyses_router)