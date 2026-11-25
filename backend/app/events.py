"""SSE event broadcasting — in-process asyncio queues, one per connected client."""

import asyncio
import json
import logging
from typing import AsyncGenerator

from starlette.requests import Request

logger = logging.getLogger(__name__)

_clients: list[asyncio.Queue] = []


async def broadcast(event: dict) -> None:
    """Push an event to every connected SSE client."""
    payload = json.dumps(event)
    dead = []
    for q in _clients:
        try:
            q.put_nowait(payload)
        except asyncio.QueueFull:
            dead.append(q)
    for q in dead:
        try:
            _clients.remove(q)
        except ValueError:
            pass


async def event_generator(request: Request) -> AsyncGenerator[str, None]:
    """Yield SSE-formatted strings for one connected client."""
    q: asyncio.Queue = asyncio.Queue(maxsize=100)
    _clients.append(q)
    try:
        while True:
            if await request.is_disconnected():
                break
            try:
                payload = await asyncio.wait_for(q.get(), timeout=15.0)
                yield f"data: {payload}\n\n"
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"
    finally:
        try:
            _clients.remove(q)
        except ValueError:
            pass


def mask_number(raw: str) -> str:
    """Return +234****1234 style masked number."""
    raw = raw.strip()
    if len(raw) <= 7:
        return raw[:3] + "****"
    return raw[:4] + "****" + raw[-4:]
