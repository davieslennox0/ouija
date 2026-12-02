"""HELP handler — returns a fixed command-list SMS (fits in one segment).

No angle brackets: sms_guard strips them as markdown-like chars.
"""

_HELP_TEXT = (
    "ASK your question | "
    "PRICE BTC NGN | "
    "REMIND 6pm text | "
    "TRANSLATE yoruba text | "
    "MORE | FORGET | HELP"
)

# Verify at import time that the help text fits in one GSM-7 segment (<=160)
assert len(_HELP_TEXT) <= 160, f"HELP text too long: {len(_HELP_TEXT)} chars"


def handle_help() -> str:
    return _HELP_TEXT
