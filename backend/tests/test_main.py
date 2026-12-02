"""Integration tests for the FastAPI app."""

import hashlib
import hmac
import json
import os
import time

import pytest
import respx
import httpx
from httpx import AsyncClient, ASGITransport

os.environ.update(
    {
        "DATABASE_URL": "sqlite:///:memory:",
        "WEBHOOK_SECRET": "test-secret",
        "PHONE_SALT": "test-salt",
        "LLM_BASE_URL": "https://api.cerebras.ai/v1",
        "LLM_API_KEY": "test-key",
        "LLM_MODEL": "test-model",
        "SMS_GATEWAY_USER": "u",
        "SMS_GATEWAY_PASS": "p",
        "SMS_GATEWAY_API": "https://api.sms-gate.app/3rdparty/v1",
        "GATEWAY_NUMBERS": "+2348134300712",
        "GATEWAY_SIM": "2",
    }
)

# Patch gateway and scheduler before importing app to avoid real network calls
from unittest.mock import AsyncMock, MagicMock, patch

import app.gateway as gw_mod
import app.main as main_mod
import app.scheduler as sched_mod

_mock_gw = MagicMock()
_mock_gw.send = AsyncMock()
_mock_gw.register_webhook = AsyncMock()
_mock_gw.aclose = AsyncMock()
gw_mod.gateway = _mock_gw
main_mod.gateway = _mock_gw  # main.py binds gateway at import time

_mock_sched = MagicMock()
_mock_sched.start = MagicMock()
_mock_sched.shutdown = MagicMock()
_mock_sched.add_job = MagicMock()
sched_mod._scheduler = _mock_sched

from app.main import app as fastapi_app  # noqa: E402


def _sign(body: bytes, secret: str = "test-secret") -> dict:
    ts = str(int(time.time()))
    message = body + ts.encode()
    sig = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return {"X-Signature": sig, "X-Timestamp": ts}


def _sms_payload(message: str, message_id: str = "msg001", sender: str = "+2348012345678", sim_number: int = 2) -> bytes:
    return json.dumps(
        {
            "event": "sms:received",
            "deviceId": "testdevice",
            "id": "envelope1",
            "webhookId": "wh1",
            "payload": {
                "messageId": message_id,
                "message": message,
                "sender": sender,
                "recipient": "+2348087654321",
                "simNumber": sim_number,
                "receivedAt": "2024-06-07T11:41:31.000+07:00",
            },
        }
    ).encode()


@pytest.fixture
async def client():
    # Ensure tables exist on the same in-memory engine the app will use
    from app.db import create_tables
    create_tables()
    async with AsyncClient(
        transport=ASGITransport(app=fastapi_app), base_url="http://test"
    ) as c:
        yield c


@pytest.mark.asyncio
async def test_health(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_webhook_missing_signature_returns_401(client):
    body = _sms_payload("OUIJA HELP")
    resp = await client.post(
        "/webhook/sms",
        content=body,
        headers={"Content-Type": "application/json"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_webhook_wrong_signature_returns_401(client):
    body = _sms_payload("OUIJA HELP")
    headers = _sign(body, secret="wrong-secret")
    headers["Content-Type"] = "application/json"
    resp = await client.post("/webhook/sms", content=body, headers=headers)
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_webhook_help_returns_200(client):
    body = _sms_payload("OUIJA HELP", message_id="help001")
    headers = _sign(body)
    headers["Content-Type"] = "application/json"
    resp = await client.post("/webhook/sms", content=body, headers=headers)
    assert resp.status_code == 200
    # Gateway send should have been called with the help text
    _mock_gw.send.assert_called()


@pytest.mark.asyncio
async def test_webhook_idempotency(client):
    body = _sms_payload("OUIJA HELP", message_id="dedup001")
    headers = _sign(body)
    headers["Content-Type"] = "application/json"
    _mock_gw.send.reset_mock()
    # First call
    await client.post("/webhook/sms", content=body, headers=headers)
    first_call_count = _mock_gw.send.call_count
    # Second call with same messageId
    await client.post("/webhook/sms", content=body, headers=headers)
    # send should not have been called again
    assert _mock_gw.send.call_count == first_call_count


@pytest.mark.asyncio
async def test_non_sms_received_event_ignored(client):
    body = json.dumps({"event": "system:ping", "payload": {"health": "ok"}}).encode()
    headers = _sign(body)
    headers["Content-Type"] = "application/json"
    _mock_gw.send.reset_mock()
    resp = await client.post("/webhook/sms", content=body, headers=headers)
    assert resp.status_code == 200
    assert not _mock_gw.send.called


@pytest.mark.asyncio
async def test_no_trigger_message_never_sent_or_stored(client):
    """SMS without trigger word: 200, nothing sent, nothing in DB."""
    from app.db import get_engine
    from app.models import Event
    from sqlmodel import Session, select

    body = _sms_payload("What is the meaning of life?", message_id="notrigger001")
    headers = _sign(body)
    headers["Content-Type"] = "application/json"
    _mock_gw.send.reset_mock()
    resp = await client.post("/webhook/sms", content=body, headers=headers)
    assert resp.status_code == 200
    assert not _mock_gw.send.called
    with Session(get_engine()) as s:
        ev = s.exec(select(Event).where(Event.message_id == "notrigger001")).first()
    assert ev is None


@pytest.mark.asyncio
async def test_trigger_word_case_insensitive(client):
    """ouija / Ouija / OUIJA all trigger processing."""
    for variant, mid in [("ouija HELP", "trig001"), ("Ouija HELP", "trig002"), ("OUIJA HELP", "trig003")]:
        body = _sms_payload(variant, message_id=mid)
        headers = _sign(body)
        headers["Content-Type"] = "application/json"
        _mock_gw.send.reset_mock()
        resp = await client.post("/webhook/sms", content=body, headers=headers)
        assert resp.status_code == 200, f"Failed for variant: {variant!r}"
        _mock_gw.send.assert_called()
