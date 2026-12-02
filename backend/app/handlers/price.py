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

MARKETS_DOWN = "The spirits cannot read the markets right now."

# Per-(coin_id, currency) price cache so bursts of identical questions
# don't trip CoinGecko's free-tier rate limit. Only successful, positive
# prices are cached — failures are always retried.
_PRICE_TTL = 60.0
_price_cache: dict[tuple[str, str], tuple[float, float]] = {}  # key -> (ts, price)

_client: Optional[httpx.AsyncClient] = None
_lock = asyncio.Lock()

# ---------------------------------------------------------------------------
# Symbol → CoinGecko ID overrides
# Bypasses the coin-list symbol search for symbols where the shortest-id
# heuristic would pick the wrong coin.
# ---------------------------------------------------------------------------
_ID_OVERRIDES: dict[str, str] = {
    "PAXG": "pax-gold",   # gold proxy
    "USDT": "tether",     # USD/NGN rate proxy
    "BTC":  "bitcoin",
    "ETH":  "ethereum",
    "BNB":  "binancecoin",
    "XRP":  "ripple",
    "SOL":  "solana",
    "ADA":  "cardano",
    "DOGE": "dogecoin",
    "DOT":  "polkadot",
    "LTC":  "litecoin",
    "LINK": "chainlink",
    "AVAX": "avalanche-2",
    "TRX":  "tron",
    "SHIB": "shiba-inu",
    "USDC": "usd-coin",
    "GOLD": "pax-gold",   # direct "PRICE GOLD"
}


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
    """Return CoinGecko coin ID for symbol, checking overrides before the coin list."""
    override = _ID_OVERRIDES.get(symbol.upper())
    if override:
        return override
    coins = await _get_coin_list(client)
    sym_lower = symbol.lower()
    matches = [c for c in coins if c.get("symbol", "").lower() == sym_lower]
    if not matches:
        return None
    matches.sort(key=lambda c: len(c["id"]))
    return matches[0]["id"]


def _fmt_price(symbol: str, value: float, currency: str) -> str:
    """Format a price string, with special labels for gold and USD/NGN proxies."""
    sym = symbol.upper()
    if currency != "NGN" and value < 1:
        # Sub-dollar coins (SHIB, DOGE…) must never collapse to "$0.00"
        return f"{sym}: ${value:,.8f}".rstrip("0").rstrip(".") + " USD"
    if sym == "PAXG":
        # Display as gold price, not as "PAXG"
        if currency == "NGN":
            return f"Gold: {value:,.0f} NGN/oz"
        return f"Gold: ${value:,.2f} USD/oz"
    if sym == "USDT" and currency == "NGN":
        # USDT is used as the USD/NGN proxy; show as exchange rate
        return f"USD/NGN: {value:,.2f}"
    if currency == "NGN":
        return f"{sym}: {value:,.0f} NGN"
    return f"{sym}: ${value:,.2f} USD"


async def handle_price(
    symbol: str,
    currency: str,
    client: Optional[httpx.AsyncClient] = None,
) -> str:
    """Return a formatted price string or MARKETS_DOWN. Never returns a 0 price."""
    http = client or _get_client()

    try:
        coin_id = await _resolve_id(symbol, http)
    except Exception as exc:
        logger.warning("PRICE resolve failed for %s: %s", symbol, exc)
        return MARKETS_DOWN
    if coin_id is None:
        return f"Unknown coin: {symbol}. Check the symbol and try again."

    cur_lower = currency.lower()
    key = (coin_id, cur_lower)
    hit = _price_cache.get(key)
    if hit and time.monotonic() - hit[0] < _PRICE_TTL:
        return _fmt_price(symbol, hit[1], currency)

    try:
        resp = await http.get(
            f"{_COINGECKO_BASE}/simple/price",
            params={"ids": coin_id, "vs_currencies": cur_lower},
        )
        if not resp.is_success:
            logger.warning("CoinGecko %s for %s/%s", resp.status_code, coin_id, cur_lower)
            return MARKETS_DOWN
        price = float(resp.json()[coin_id][cur_lower])
    except Exception as exc:
        logger.warning("PRICE fetch/parse failed for %s/%s: %s", coin_id, cur_lower, exc)
        return MARKETS_DOWN

    if not price or price <= 0 or price != price:  # 0, negative, NaN
        logger.warning("CoinGecko returned non-positive price for %s: %r", coin_id, price)
        return MARKETS_DOWN

    _price_cache[key] = (time.monotonic(), price)
    return _fmt_price(symbol, price, currency)
