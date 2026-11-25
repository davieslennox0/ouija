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
    yield
    pm._coin_list_cache = []
    pm._coin_list_ts = 0.0


def _make_client(router):
    return httpx.AsyncClient(transport=httpx.MockTransport(router.handler))


@pytest.mark.asyncio
async def test_price_btc_usd():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/coins/list").mock(return_value=httpx.Response(200, json=COIN_LIST))
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"bitcoin": {"usd": 67432.0}})
        )
        result = await handle_price("BTC", "USD", client=_make_client(r))
    assert "BTC" in result
    assert "67,432" in result
    assert "USD" in result


@pytest.mark.asyncio
async def test_price_eth_ngn():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/coins/list").mock(return_value=httpx.Response(200, json=COIN_LIST))
        r.get(f"{BASE}/simple/price").mock(
            return_value=httpx.Response(200, json={"ethereum": {"ngn": 5_000_000.0}})
        )
        result = await handle_price("ETH", "NGN", client=_make_client(r))
    assert "ETH" in result
    assert "NGN" in result


@pytest.mark.asyncio
async def test_price_unknown_symbol():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/coins/list").mock(return_value=httpx.Response(200, json=COIN_LIST))
        result = await handle_price("FAKE", "USD", client=_make_client(r))
    assert "Unknown" in result or "unknown" in result


@pytest.mark.asyncio
async def test_price_api_error():
    with respx.MockRouter(assert_all_mocked=False) as r:
        r.get(f"{BASE}/coins/list").mock(return_value=httpx.Response(200, json=COIN_LIST))
        r.get(f"{BASE}/simple/price").mock(return_value=httpx.Response(503, text="Down"))
        result = await handle_price("BTC", "USD", client=_make_client(r))
    assert "unavailable" in result.lower() or "try again" in result.lower()
