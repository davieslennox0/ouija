"""Tests for PRICE handler."""

import pytest
import respx
import httpx

import app.handlers.price as pm
from app.handlers.price import handle_price

COIN_LIST = [
    {"id": "bitcoin",  "symbol": "btc", "name": "Bitcoin"},
    {"id": "ethereum", "symbol": "eth", "name": "Ethereum"},
    {"id": "solana",   "symbol": "sol", "name": "Solana"},
]

BASE = "https://api.coingecko.com/api/v3"


@pytest.fixture(autouse=True)
def reset_cache():
    pm._coin_list_cache = []
    pm._coin_list_ts = 0.0
    pm._price_cache.clear()
    yield
    pm._coin_list_cache = []
    pm._coin_list_ts = 0.0
    pm._price_cache.clear()


def _make_client(router):
    return httpx.AsyncClient(transport=httpx.MockTransport(router.handler))


@pytest.mark.asyncio
async def test_price_btc_usd():
    # BTC is in _ID_OVERRIDES so no coin-list fetch occurs
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"bitcoin": {"usd": 67432.0}})
        )
        result = await handle_price("BTC", "USD", client=_make_client(r))
    assert "BTC" in result
    assert "67,432" in result
    assert "USD" in result


@pytest.mark.asyncio
async def test_price_eth_ngn():
    # ETH is in _ID_OVERRIDES so no coin-list fetch occurs
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"ethereum": {"ngn": 5_000_000.0}})
        )
        result = await handle_price("ETH", "NGN", client=_make_client(r))
    assert "ETH" in result
    assert "NGN" in result


@pytest.mark.asyncio
async def test_price_unknown_symbol():
    # FAKE is not in overrides, falls through to coin list
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/coins/list").mock(return_value=httpx.Response(200, json=COIN_LIST))
        result = await handle_price("FAKE", "USD", client=_make_client(r))
    assert "Unknown" in result or "unknown" in result


@pytest.mark.asyncio
async def test_price_api_error():
    # BTC is in _ID_OVERRIDES so no coin-list fetch occurs
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(return_value=httpx.Response(503, text="Down"))
        result = await handle_price("BTC", "USD", client=_make_client(r))
    assert result == "The spirits cannot read the markets right now."


@pytest.mark.asyncio
async def test_price_gold_usd():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"pax-gold": {"usd": 3582.52}})
        )
        result = await handle_price("PAXG", "USD", client=_make_client(r))
    assert "Gold" in result
    assert "3,582" in result
    assert "USD" in result
    assert "oz" in result


@pytest.mark.asyncio
async def test_price_gold_ngn():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"pax-gold": {"ngn": 4_860_579.0}})
        )
        result = await handle_price("PAXG", "NGN", client=_make_client(r))
    assert "Gold" in result
    assert "NGN" in result
    assert "oz" in result


@pytest.mark.asyncio
async def test_price_usd_ngn_rate():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"tether": {"ngn": 1355.64}})
        )
        result = await handle_price("USDT", "NGN", client=_make_client(r))
    assert "USD/NGN" in result
    assert "1,355" in result


@pytest.mark.asyncio
async def test_price_zero_never_sent():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"bitcoin": {"usd": 0}}))
        result = await handle_price("BTC", "USD", client=_make_client(r))
    assert result == "The spirits cannot read the markets right now."
    assert "0.00" not in result


@pytest.mark.asyncio
async def test_price_malformed_response():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={}))
        result = await handle_price("BTC", "USD", client=_make_client(r))
    assert result == "The spirits cannot read the markets right now."


@pytest.mark.asyncio
async def test_price_network_error():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(side_effect=httpx.ConnectError("boom"))
        result = await handle_price("BTC", "USD", client=_make_client(r))
    assert result == "The spirits cannot read the markets right now."


@pytest.mark.asyncio
async def test_price_btc_uses_bitcoin_id():
    with respx.MockRouter(assert_all_mocked=False) as r:
        route = r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"bitcoin": {"usd": 59781}}))
        result = await handle_price("BTC", "USD", client=_make_client(r))
    assert route.calls[0].request.url.params["ids"] == "bitcoin"
    assert result == "BTC: $59,781.00 USD"


@pytest.mark.asyncio
async def test_price_sub_dollar_not_zero():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"shiba-inu": {"usd": 0.00001234}}))
        result = await handle_price("SHIB", "USD", client=_make_client(r))
    assert "0.00001234" in result and "$0.00 " not in result


@pytest.mark.asyncio
async def test_price_cached_for_60s(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(pm.time, "monotonic", lambda: now[0])
    with respx.MockRouter(assert_all_mocked=False) as r:
        route = r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"bitcoin": {"usd": 50000}}))
        c = _make_client(r)
        a = await handle_price("BTC", "USD", client=c)
        b = await handle_price("BTC", "USD", client=c)
        assert route.call_count == 1 and a == b
        # Different currency is a separate cache entry
        route.mock(return_value=httpx.Response(200, json={"bitcoin": {"ngn": 7e7}}))
        await handle_price("BTC", "NGN", client=c)
        assert route.call_count == 2
        # Expires after 60s
        now[0] += 61
        route.mock(return_value=httpx.Response(200, json={"bitcoin": {"usd": 51000}}))
        assert await handle_price("BTC", "USD", client=c) == "BTC: $51,000.00 USD"
        assert route.call_count == 3


@pytest.mark.asyncio
async def test_price_failure_not_cached():
    with respx.MockRouter(assert_all_mocked=False) as r:
        route = r.get(f"{BASE}/simple/price").mock(return_value=httpx.Response(429))
        c = _make_client(r)
        assert await handle_price("BTC", "USD", client=c) == pm.MARKETS_DOWN
        route.mock(return_value=httpx.Response(200, json={"bitcoin": {"usd": 50000}}))
        assert await handle_price("BTC", "USD", client=c) == "BTC: $50,000.00 USD"
