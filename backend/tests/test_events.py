"""Tests for SSE event broadcasting."""

import asyncio
import json
import pytest

from app.events import broadcast, mask_number
import app.events as events_mod


@pytest.fixture(autouse=True)
def clear_clients():
    events_mod._clients.clear()
    yield
    events_mod._clients.clear()


@pytest.mark.asyncio
async def test_broadcast_delivers_to_connected_queue():
    q = asyncio.Queue()
    events_mod._clients.append(q)
    await broadcast({"type": "inbound", "text": "hello"})
    assert not q.empty()
    payload = q.get_nowait()
    data = json.loads(payload)
    assert data["type"] == "inbound"


@pytest.mark.asyncio
async def test_broadcast_delivers_to_multiple_clients():
    queues = [asyncio.Queue() for _ in range(3)]
    events_mod._clients.extend(queues)
    await broadcast({"type": "test"})
    for q in queues:
        assert not q.empty()


@pytest.mark.asyncio
async def test_broadcast_no_clients_no_error():
    # Should not raise even with no connected clients
    await broadcast({"type": "test"})


def test_mask_number_long():
    assert mask_number("+2348012345678") == "+234****5678"


def test_mask_number_short():
    result = mask_number("+1234")
    assert "****" in result


def test_mask_number_strips_whitespace():
    assert mask_number("  +2348012345678  ") == "+234****5678"
