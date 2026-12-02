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


@pytest.mark.asyncio
async def test_consecutive_questions_never_mix_text(client):
    """Two consecutive questions from the same sender send separate replies with no cross-contamination."""
    from unittest.mock import patch

    sender = "+2340000000099"

    with patch("app.main.handle_ask") as mock_ask:
        # First question
        mock_ask.return_value = ("answer to question one", 5)
        body = _sms_payload("OUIJA ask question one", message_id="consec001", sender=sender)
        headers = _sign(body)
        headers["Content-Type"] = "application/json"
        _mock_gw.send.reset_mock()
        await client.post("/webhook/sms", content=body, headers=headers)
        sent1 = _mock_gw.send.call_args[0][1]

        # Second question
        mock_ask.return_value = ("answer to question two", 5)
        body = _sms_payload("OUIJA ask question two", message_id="consec002", sender=sender)
        headers = _sign(body)
        headers["Content-Type"] = "application/json"
        _mock_gw.send.reset_mock()
        await client.post("/webhook/sms", content=body, headers=headers)
        sent2 = _mock_gw.send.call_args[0][1]

    # Each reply must contain only its own answer text
    assert "question one" in sent1
    assert "question two" not in sent1
    assert "question two" in sent2
    assert "question one" not in sent2


@pytest.mark.asyncio
async def test_more_buffer_isolated_per_question(client):
    """MORE must only serve overflow from the most recent paged answer, not a prior one."""
    from unittest.mock import patch
    from app.sms_guard import _MORE_SUFFIX

    # Build a long answer that will page (>306 GSM-7 chars)
    long_answer_1 = "first " * 60   # ~360 chars, will page
    long_answer_2 = "second " * 60  # different content

    sender = "+2340000000001"

    with patch("app.main.handle_ask") as mock_ask:
        # First question → long_answer_1
        mock_ask.return_value = (long_answer_1, 10)
        body = _sms_payload("OUIJA ask question one", message_id="more001", sender=sender)
        headers = _sign(body)
        headers["Content-Type"] = "application/json"
        _mock_gw.send.reset_mock()
        await client.post("/webhook/sms", content=body, headers=headers)
        sent1 = _mock_gw.send.call_args[0][1]
        assert _MORE_SUFFIX in sent1

        # Second question → long_answer_2
        mock_ask.return_value = (long_answer_2, 10)
        body = _sms_payload("OUIJA ask question two", message_id="more002", sender=sender)
        headers = _sign(body)
        headers["Content-Type"] = "application/json"
        _mock_gw.send.reset_mock()
        await client.post("/webhook/sms", content=body, headers=headers)
        sent2 = _mock_gw.send.call_args[0][1]
        assert _MORE_SUFFIX in sent2

        # NOW send MORE — must deliver overflow from question two, not question one
        body = _sms_payload("OUIJA MORE", message_id="more003", sender=sender)
        headers = _sign(body)
        headers["Content-Type"] = "application/json"
        _mock_gw.send.reset_mock()
        await client.post("/webhook/sms", content=body, headers=headers)
        sent_more = _mock_gw.send.call_args[0][1]

        assert "first" not in sent_more, f"MORE leaked text from question 1: {sent_more!r}"
        assert "second" in sent_more, f"MORE should contain question 2 overflow: {sent_more!r}"


async def _post(client, text, mid, sender="+2340000000777"):
    body = _sms_payload(text, message_id=mid, sender=sender)
    headers = _sign(body)
    headers["Content-Type"] = "application/json"
    return await client.post("/webhook/sms", content=body, headers=headers)


@pytest.mark.asyncio
async def test_more_never_resends_already_delivered_text(client):
    """Live bug: text from seg2 of the previous reply re-appeared after MORE."""
    from unittest.mock import patch
    words = [f"w{i}" for i in range(200)]
    long_answer = " ".join(words)
    with patch("app.main.handle_ask") as mock_ask:
        mock_ask.return_value = (long_answer, 1)
        _mock_gw.send.reset_mock()
        await _post(client, "OUIJA ask long", "nodup001")
        first = _mock_gw.send.call_args[0][1]
        await _post(client, "OUIJA MORE", "nodup002")
        more = _mock_gw.send.call_args[0][1]
    sent_first = set(first.replace("Reply MORE", "").split())
    sent_more = set(more.replace("Reply MORE", "").split())
    assert not (sent_first & sent_more), f"overlap: {sorted(sent_first & sent_more)[:5]}"
    # And the next word after the first reply is where MORE starts
    last_first = first.replace("Reply MORE", "").split()[-1]
    assert more.split()[0] == words[words.index(last_first) + 1]


@pytest.mark.asyncio
async def test_short_answer_clears_stale_more_buffer(client):
    from unittest.mock import patch
    with patch("app.main.handle_ask") as mock_ask:
        mock_ask.return_value = ("old " * 120, 1)
        await _post(client, "OUIJA ask long", "stale001", sender="+2340000000778")
        mock_ask.return_value = ("short answer", 1)
        await _post(client, "OUIJA ask short", "stale002", sender="+2340000000778")
        _mock_gw.send.reset_mock()
        await _post(client, "OUIJA MORE", "stale003", sender="+2340000000778")
    sent = _mock_gw.send.call_args[0][1]
    assert "old" not in sent


@pytest.mark.asyncio
async def test_two_segment_reply_is_one_send_call(client):
    from unittest.mock import patch
    with patch("app.main.handle_ask") as mock_ask:
        mock_ask.return_value = ("word " * 120, 1)
        _mock_gw.send.reset_mock()
        await _post(client, "OUIJA ask long", "single001")
    assert _mock_gw.send.call_count == 1


@pytest.mark.asyncio
async def test_seen_set_blocks_replay_before_event_persisted(client):
    """Concurrent duplicate: messageId already claimed in seen-set → no reply."""
    from sqlmodel import Session
    from app.db import get_engine
    from app.models import SeenMessage
    with Session(get_engine()) as s:
        s.add(SeenMessage(message_id="claimed001"))
        s.commit()
    _mock_gw.send.reset_mock()
    resp = await _post(client, "OUIJA HELP", "claimed001")
    assert resp.status_code == 200
    _mock_gw.send.assert_not_called()


@pytest.mark.asyncio
async def test_messageid_recorded_in_seen_set(client):
    from sqlmodel import Session
    from app.db import get_engine
    from app.models import SeenMessage
    await _post(client, "OUIJA HELP", "record001")
    with Session(get_engine()) as s:
        assert s.get(SeenMessage, "record001") is not None


@pytest.mark.asyncio
async def test_no_trigger_not_recorded_in_seen_set(client):
    from sqlmodel import Session
    from app.db import get_engine
    from app.models import SeenMessage
    await _post(client, "hello there", "private001")
    with Session(get_engine()) as s:
        assert s.get(SeenMessage, "private001") is None
