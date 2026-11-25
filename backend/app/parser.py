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
_TRANS   = re.compile(
    r"^translate\s+(yoruba|igbo|hausa|pidgin)\s+(.+)$", re.I | re.S
)

# REMIND: "REMIND <time_expr> <reminder_text>"
# Time expression may be 1-4 tokens; we try dateparser to find the boundary.
_REMIND_PREFIX = re.compile(r"^remind\s+", re.I)

_LANGS = {"yoruba", "igbo", "hausa", "pidgin"}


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
        return ("PRICE", {"symbol": m.group(1).upper(), "currency": currency})

    m = _TRANS.match(text)
    if m:
        return ("TRANSLATE", {"lang": m.group(1).lower(), "text": m.group(2).strip()})

    if _REMIND_PREFIX.match(text):
        rest = _REMIND_PREFIX.sub("", text).strip()
        parsed = _parse_remind(rest)
        if parsed:
            return ("REMIND", parsed)
        # Couldn't parse time — fall through to ASK

    # Default: treat the whole message as a question
    return ("ASK", {"question": text})
