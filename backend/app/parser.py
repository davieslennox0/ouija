"""
Command parser: maps raw SMS text → (command_name, kwargs).

Falls through to ASK for any unrecognised input.
"""

import re

# ---------------------------------------------------------------------------
# Patterns
# ---------------------------------------------------------------------------

_MORE    = re.compile(r"^more\s*$", re.I)
_HELP    = re.compile(r"^help\s*$", re.I)
_FORGET  = re.compile(r"^forget\s*$", re.I)
_ASK     = re.compile(r"^ask\s+(.+)$", re.I | re.S)
_PRICE   = re.compile(r"^price\s+(\S+)(?:\s+(NGN|USD))?\s*$", re.I)
_NEWS    = re.compile(r"^news\s+(.+)$", re.I | re.S)
_TRANS   = re.compile(
    r"^translate\s+(yoruba|igbo|hausa|pidgin)\s+(.+)$", re.I | re.S
)

# REMIND: "REMIND <time_expr> <reminder_text>"
# Time expression may be 1-4 tokens; we try dateparser to find the boundary.
_REMIND_PREFIX = re.compile(r"^remind\s+", re.I)

_LANGS = {"yoruba", "igbo", "hausa", "pidgin"}

# ---------------------------------------------------------------------------
# Price-intent aliases
# Natural names / tickers → canonical CoinGecko symbol used by handle_price.
# Gold maps to PAXG (PAX Gold, a gold-backed token on CoinGecko).
# Dollar/USD maps to USDT so we get the USDT/NGN rate from CoinGecko.
# ---------------------------------------------------------------------------

_PRICE_ALIASES: dict[str, str] = {
    # Gold
    "gold": "PAXG",
    "xau": "PAXG",
    # Dollar / USD → USDT for USD-NGN rate
    "dollar": "USDT",
    "dollars": "USDT",
    "usd": "USDT",
    "$": "USDT",
    # Common crypto full names
    "bitcoin": "BTC",
    "ethereum": "ETH",
    "ether": "ETH",
    "solana": "SOL",
    "bnb": "BNB",
    "binance": "BNB",
    "ripple": "XRP",
    "dogecoin": "DOGE",
    "doge": "DOGE",
    "litecoin": "LTC",
    "cardano": "ADA",
    "polkadot": "DOT",
    "chainlink": "LINK",
    "avalanche": "AVAX",
    "tron": "TRX",
    "shiba": "SHIB",
    "shib": "SHIB",
    "tether": "USDT",
    "usdc": "USDC",
    "naira": "USDT",   # "naira rate" / "dollar to naira" → USDT NGN
    "exchange": "USDT",  # "exchange rate" → USD/NGN
}

# Natural-language detection only fires for assets we can reliably price.
from app.handlers.price import _ID_OVERRIDES as _PRICE_IDS  # noqa: E402

_KNOWN_PRICE_SYMBOLS: set[str] = set(_PRICE_ALIASES.values()) | set(_PRICE_IDS)

# Patterns that signal a price question.
# Each yields (raw_symbol_token, currency_hint) where currency_hint is
# "NGN", "USD", or "" (meaning: infer from context).
#
# Order matters — more specific patterns first.
_PRICE_INTENT_PATTERNS: list[tuple[re.Pattern, str, str]] = [
    # "dollar to naira" / "USD to naira" / "$ to naira"
    (re.compile(
        r"^(?:how\s+much\s+is\s+)?(?:dollar|usd|\$)\s+(?:to|in)\s+naira\b",
        re.I), "USDT", "NGN"),
    # "naira to dollar" / "naira to usd"
    (re.compile(
        r"^(?:how\s+much\s+is\s+)?naira\s+(?:to|in)\s+(?:dollar|usd|\$)\b",
        re.I), "USDT", "NGN"),
    # "X to naira" / "X in naira"  — where X is a known symbol/name
    (re.compile(
        r"^(?:how\s+much\s+is\s+)?(\S+)\s+(?:to|in)\s+naira\b",
        re.I), "__group1__", "NGN"),
    # "price of X [in NGN/USD]"
    (re.compile(
        r"^(?:what(?:'s|\s+is)\s+)?(?:the\s+)?price\s+of\s+(\S+)(?:\s+(?:in\s+)?(ngn|usd))?\s*[?.]?$",
        re.I), "__group1__", "__group2__"),
    # "X price [in NGN/USD]" / "X's price"
    (re.compile(
        r"^(\S+?)(?:'s)?\s+price(?:\s+(?:in\s+)?(ngn|usd))?\s*[?.]?$",
        re.I), "__group1__", "__group2__"),
    # "how much is X" / "how much does X cost" [in NGN/USD]
    (re.compile(
        r"^how\s+much\s+(?:is|does|costs?)\s+(\S+)(?:\s+cost)?(?:\s+(?:in\s+)?(ngn|usd))?\s*[?.]?$",
        re.I), "__group1__", "__group2__"),
    # "current price of X" / "latest price of X"
    (re.compile(
        r"^(?:current|latest|today(?:'s)?)\s+price\s+of\s+(\S+)(?:\s+(?:in\s+)?(ngn|usd))?\s*[?.]?$",
        re.I), "__group1__", "__group2__"),
    # "naira rate" / "dollar rate today" / "what's the dollar exchange rate"
    (re.compile(
        r"^(?:what(?:'s|\s+is)\s+)?(?:the\s+)?(?:today'?s\s+)?(\S+)\s+(?:exchange\s+)?rate"
        r"(?:\s+today)?\s*[?.]?$",
        re.I), "__group1__", ""),
    # "what is bitcoin trading at"
    (re.compile(
        r"^what\s+is\s+(\S+)\s+trading\s+at\s*[?.]?$",
        re.I), "__group1__", ""),
    # "gold price today" / "bitcoin price today"
    (re.compile(
        r"^(\S+)\s+price\s+today\s*[?.]?$",
        re.I), "__group1__", ""),
]


def _detect_price_intent(text: str) -> tuple[str, str] | None:
    """
    Try to detect a natural-language price question.
    Returns (symbol, currency) if detected, None otherwise.
    currency is "NGN" or "USD" (default "USD" when unspecified).
    symbol is the canonical ticker for handle_price.
    """
    stripped = text.strip()

    for pattern, sym_rule, cur_rule in _PRICE_INTENT_PATTERNS:
        m = pattern.match(stripped)
        if not m:
            continue

        # Resolve symbol
        if sym_rule == "__group1__":
            raw = m.group(1).lower().rstrip("?.,!")
        else:
            raw = sym_rule.lower()

        symbol = _PRICE_ALIASES.get(raw, raw.upper())
        if symbol not in _KNOWN_PRICE_SYMBOLS:
            # e.g. "how much is rent?" — not an asset; let ASK handle it
            continue

        # Resolve currency
        if cur_rule == "__group2__":
            g = m.group(2) if m.lastindex and m.lastindex >= 2 else None
            currency = g.upper() if g else "USD"
        elif cur_rule:
            currency = cur_rule.upper()
        else:
            currency = "USD"

        # For USDT used as USD/NGN proxy, always use NGN so the display is useful
        if symbol == "USDT" and currency == "USD":
            currency = "NGN"

        return symbol, currency

    return None


def _parse_remind(rest: str) -> dict | None:
    """
    Split "time_expr   reminder_text" from the remainder after 'REMIND '.

    Strategy: try dateparser.parse on progressively longer prefixes
    (1 to min(4, len-1) tokens). Take the *shortest* prefix that parses
    so we don't eat into the reminder text.

    Special case: phrases starting with "in" need at least 3 tokens
    (e.g. "in 2 hours") — "in 2" alone is too ambiguous.
    """
    try:
        import dateparser
    except ImportError:
        return None

    tokens = rest.split()
    if len(tokens) < 2:
        return None

    starts_with_in = tokens[0].lower() == "in"

    # Try shortest-first; stop at first successful parse
    for n in range(1, min(5, len(tokens))):
        # "in N" (2 tokens) is too ambiguous — require the unit too
        if starts_with_in and n < 3:
            continue
        candidate = " ".join(tokens[:n])
        dt = dateparser.parse(candidate, languages=["en"])
        if dt is not None:
            reminder_text = " ".join(tokens[n:])
            if reminder_text:
                return {"time_str": candidate, "text": reminder_text}

    return None


def parse_command(raw: str) -> tuple[str, dict]:
    """
    Parse raw SMS text into (command, kwargs).

    Returns one of:
      ("MORE",      {})
      ("HELP",      {})
      ("FORGET",    {})
      ("ASK",       {"question": str})
      ("PRICE",     {"symbol": str, "currency": str})   # currency defaults to "USD"
      ("REMIND",    {"time_str": str, "text": str})
      ("TRANSLATE", {"lang": str, "text": str})
    """
    text = raw.strip()

    if _MORE.match(text):
        return ("MORE", {})

    if _HELP.match(text):
        return ("HELP", {})

    if _FORGET.match(text):
        return ("FORGET", {})

    m = _ASK.match(text)
    if m:
        return ("ASK", {"question": m.group(1).strip()})

    m = _PRICE.match(text)
    if m:
        currency = (m.group(2) or "USD").upper()
        raw_sym = m.group(1).lower()
        symbol = _PRICE_ALIASES.get(raw_sym, raw_sym.upper())
        return ("PRICE", {"symbol": symbol, "currency": currency})

    m = _NEWS.match(text)
    if m:
        return ("NEWS", {"topic": m.group(1).strip()})

    m = _TRANS.match(text)
    if m:
        return ("TRANSLATE", {"lang": m.group(1).lower(), "text": m.group(2).strip()})

    if _REMIND_PREFIX.match(text):
        rest = _REMIND_PREFIX.sub("", text).strip()
        parsed = _parse_remind(rest)
        if parsed:
            return ("REMIND", parsed)
        # Couldn't parse time — fall through to ASK

    # Natural-language price intent detection (before ASK fallthrough)
    price_hit = _detect_price_intent(text)
    if price_hit:
        symbol, currency = price_hit
        return ("PRICE", {"symbol": symbol, "currency": currency})

    # Default: treat the whole message as a question
    return ("ASK", {"question": text})
