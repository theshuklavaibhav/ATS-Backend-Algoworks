import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from contextlib import suppress

import httpx

from app.core.config import settings

logger = logging.getLogger("app.keep_alive")

_last_activity_monotonic: float = time.monotonic()


def touch_activity(now: float | None = None) -> float:
    """Record inbound HTTP or keep-alive activity and return the timestamp."""
    global _last_activity_monotonic
    _last_activity_monotonic = time.monotonic() if now is None else now
    return _last_activity_monotonic


def seconds_since_activity(now: float | None = None) -> float:
    """Return elapsed monotonic seconds since the last recorded activity."""
    current = time.monotonic() if now is None else now
    return max(0.0, current - _last_activity_monotonic)


async def ping_warm_endpoint(
    base_url: str,
    client: httpx.AsyncClient | None = None,
) -> bool:
    """Call /api/warm on the deployed service to prevent Render idle spin-down."""
    warm_url = f"{base_url.rstrip('/')}/api/warm"
    try:
        if client is not None:
            response = await client.get(warm_url)
        else:
            async with httpx.AsyncClient(timeout=30.0) as http_client:
                response = await http_client.get(warm_url)
        response.raise_for_status()
        touch_activity()
        logger.info("Keep-alive ping succeeded: %s (%s)", warm_url, response.status_code)
        return True
    except Exception as exc:
        logger.warning("Keep-alive ping failed for %s: %s", warm_url, exc)
        return False


async def keep_alive_loop(
    base_url: str,
    idle_seconds: int,
    check_interval_seconds: int,
    ping_fn: Callable[[str], Awaitable[bool]] = ping_warm_endpoint,
) -> None:
    """Periodically check idle duration and ping /api/warm before Render spin-down."""
    interval = max(1, check_interval_seconds)
    threshold = max(1, idle_seconds)
    while True:
        await asyncio.sleep(interval)
        if seconds_since_activity() >= threshold:
            await ping_fn(base_url)


def start_keep_alive() -> asyncio.Task[None] | None:
    """Start the background keep-alive monitor when enabled and configured."""
    if not settings.is_keep_alive_enabled:
        return None
    base_url = settings.effective_keep_alive_url
    touch_activity()
    logger.info(
        "Starting keep-alive monitor for %s (idle=%ss, interval=%ss)",
        base_url,
        settings.keep_alive_idle_seconds,
        settings.keep_alive_check_interval_seconds,
    )
    return asyncio.create_task(
        keep_alive_loop(
            base_url=base_url,
            idle_seconds=settings.keep_alive_idle_seconds,
            check_interval_seconds=settings.keep_alive_check_interval_seconds,
        ),
        name="keep-alive-warm-loop",
    )


async def stop_keep_alive(task: asyncio.Task[None] | None) -> None:
    """Cancel and await the keep-alive background task on shutdown."""
    if task is None:
        return
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task
