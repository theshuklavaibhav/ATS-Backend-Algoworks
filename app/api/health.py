import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db

router = APIRouter(tags=["health"])


@router.get("/api/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/warm")
async def warm_server(
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, str | float]:
    start = time.perf_counter()
    try:
        await db.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from exc
    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    return {"status": "warm", "db": "ok", "latency_ms": latency_ms}