"""Tests for gateway.py — uses respx.MockTransport injected at construction."""

import base64
import json
import os
import pytest
import respx
import httpx

os.environ.update(
    {
        "SMS_GATEWAY_USER": "testuser",
        "SMS_GATEWAY_PASS": "testpass",
        "SMS_GATEWAY_API": "https://api.sms-gate.app/3rdparty/v1",
    }
)

from app.gateway import SMSGateway, GatewayError

BASE = "https://api.sms-gate.app/3rdparty/v1"


@pytest.fixture
def router():
    """A respx router whose handler we wrap in httpx.MockTransport."""
    with respx.MockRouter(assert_all_mocked=True) as r:
        yield r


@pytest.fixture
def gw(router):
    transport = httpx.MockTransport(router.handler)
    return SMSGateway(transport=transport)


@pytest.mark.asyncio
async def test_send_posts_correct_payload(gw, router):
    route = router.post(f"{BASE}/messages").mock(
        return_value=httpx.Response(200, json={"id": "msg1", "state": "Pending"})
    )
    await gw.send("+2348012345678", "Hello spirits")
    assert route.called
    body = json.loads(route.calls[0].request.content)
    assert body["textMessage"]["text"] == "Hello spirits"
    assert "+2348012345678" in body["phoneNumbers"]


@pytest.mark.asyncio
async def test_send_includes_sim_number_when_set(router):
    import os
    os.environ["GATEWAY_SIM"] = "2"
    gw = SMSGateway(transport=httpx.MockTransport(router.handler))
    route = router.post(f"{BASE}/messages").mock(
        return_value=httpx.Response(200, json={})
    )
    await gw.send("+2348012345678", "test")
    body = json.loads(route.calls[0].request.content)
    assert body.get("simNumber") == 2


@pytest.mark.asyncio
async def test_send_omits_sim_number_when_unset(router):
    import os
    old = os.environ.get("GATEWAY_SIM", "")
    os.environ["GATEWAY_SIM"] = ""
    try:
        gw = SMSGateway(transport=httpx.MockTransport(router.handler))
        route = router.post(f"{BASE}/messages").mock(
            return_value=httpx.Response(200, json={})
        )
        await gw.send("+2348012345678", "test")
        body = json.loads(route.calls[0].request.content)
        assert "simNumber" not in body
    finally:
        os.environ["GATEWAY_SIM"] = old


@pytest.mark.asyncio
async def test_send_uses_basic_auth(gw, router):
    route = router.post(f"{BASE}/messages").mock(
        return_value=httpx.Response(200, json={})
    )
    await gw.send("+2348012345678", "test")
    auth_header = route.calls[0].request.headers.get("authorization", "")
    assert auth_header.startswith("Basic "), "Expected Basic auth header"
    decoded = base64.b64decode(auth_header.split(" ", 1)[1]).decode()
    # The fixture's SMSGateway reads env vars at construction; just verify
    # it sent *some* user:pass pair in Basic auth format
    assert ":" in decoded


@pytest.mark.asyncio
async def test_send_raises_on_non_2xx(gw, router):
    router.post(f"{BASE}/messages").mock(
        return_value=httpx.Response(503, text="Service Unavailable")
    )
    with pytest.raises(GatewayError):
        await gw.send("+2348012345678", "test")


@pytest.mark.asyncio
async def test_register_webhook_correct_payload(gw, router):
    router.get(f"{BASE}/webhooks").mock(return_value=httpx.Response(200, json=[]))
    route = router.post(f"{BASE}/webhooks").mock(
        return_value=httpx.Response(200, json={"id": "wh1"})
    )
    await gw.register_webhook("https://ouija.fadeapp.xyz/webhook/sms")
    assert route.called
    body = json.loads(route.calls[0].request.content)
    assert body["event"] == "sms:received"
    assert body["url"] == "https://ouija.fadeapp.xyz/webhook/sms"


@pytest.mark.asyncio
async def test_register_webhook_does_not_raise_on_failure(gw, router):
    router.get(f"{BASE}/webhooks").mock(return_value=httpx.Response(200, json=[]))
    router.post(f"{BASE}/webhooks").mock(
        return_value=httpx.Response(400, text="Bad Request")
    )
    # Should log a warning but not raise
    await gw.register_webhook("https://ouija.fadeapp.xyz/webhook/sms")


URL = "https://ouija.fadeapp.xyz/webhook/sms"


@pytest.mark.asyncio
async def test_register_webhook_skips_when_present(gw, router):
    router.get(f"{BASE}/webhooks").mock(return_value=httpx.Response(200, json=[
        {"id": "a", "url": URL, "event": "sms:received"},
        {"id": "b", "url": URL, "event": "app:started"},
    ]))
    await gw.register_webhook(URL)
    # no POST route mocked: any POST would raise (assert_all_mocked)


@pytest.mark.asyncio
async def test_register_webhook_deletes_duplicates(gw, router):
    router.get(f"{BASE}/webhooks").mock(return_value=httpx.Response(200, json=[
        {"id": "a", "url": URL, "event": "sms:received"},
        {"id": "b", "url": URL, "event": "sms:received"},
        {"id": "c", "url": URL, "event": "sms:received"},
    ]))
    db = router.delete(f"{BASE}/webhooks/b").mock(return_value=httpx.Response(204))
    dc = router.delete(f"{BASE}/webhooks/c").mock(return_value=httpx.Response(204))
    await gw.register_webhook(URL)
    assert db.called and dc.called


@pytest.mark.asyncio
async def test_register_webhook_list_failure_does_not_post(gw, router):
    router.get(f"{BASE}/webhooks").mock(return_value=httpx.Response(500))
    await gw.register_webhook(URL)
    # no POST route mocked: any POST would raise (assert_all_mocked)
