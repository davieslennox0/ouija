"""PRICE handler — CoinGecko free API."""

import asyncio
import logging
import time
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

_COINGECKO_BASE = "https://api.coingecko.com/api/v3"
_coin_list_cache: list[dict] = []
_coin_list_ts: float = 0.0
_CACHE_TTL = 600  # 10 minutes

_client: Optional[httpx.AsyncClient] = None
_lock = asyncio.Lock()


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=10.0)
    return _client


async def _get_coin_list(client: Optional[httpx.AsyncClient] = None) -> list[dict]:
    global _coin_list_cache, _coin_list_ts
    async with _lock:
        if time.time() - _coin_list_ts < _CACHE_TTL and _coin_list_cache:
            return _coin_list_cache
        http = client or _get_client()
        resp = await http.get(f"{_COINGECKO_BASE}/coins/list")
        if resp.is_success:
            _coin_list_cache = resp.json()
            _coin_list_ts = time.time()
        return _coin_list_cache


async def _resolve_id(symbol: str, client: Optional[httpx.AsyncClient] = None) -> Optional[str]:
    """Try symbol as coin-id first, then search the coin list."""
    coins = await _get_coin_list(client)
    sym_lower = symbol.lower()
    matches = [c for c in coins if c.get("symbol", "").lower() == sym_lower]
    if not matches:
        return None
    matches.sort(key=lambda c: len(c["id"]))
    return matches[0]["id"]


def _fmt_price(value: float, currency: str) -> str:
    if currency == "NGN":
        return f"{value:,.0f} NGN"
    return f"${value:,.2f} USD"


async def handle_price(
    symbol: str,
    currency: str,
    client: Optional[httpx.AsyncClient] = None,
) -> str:
    """Return a formatted price string or an error message."""
    http = client or _get_client()

    coin_id = await _resolve_id(symbol, http)
    if coin_id is None:
        return f"Unknown coin: {symbol}. Check the symbol and try again."

    cur_lower = currency.lower()
    resp = await http.get(
        f"{_COINGECKO_BASE}/simple/price",
        params={"ids": coin_id, "vs_currencies": cur_lower},
    )
    if not resp.is_success:
        return "Price service unavailable. Try again later."

    data = resp.json()
    if coin_id not in data or cur_lower not in data[coin_id]:
        return f"No {currency} price found for {symbol}."

    price = data[coin_id][cur_lower]
    return f"{symbol.upper()}: {_fmt_price(price, currency)}"
