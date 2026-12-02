"""HELP handler — returns a fixed command-list SMS (fits in one segment).

No angle brackets (sms_guard strips them). Reflects OUIJA trigger word.
"""

_HELP_TEXT = (
    "Start with OUIJA. "
    "OUIJA question | "
    "OUIJA NEWS topic | "
    "OUIJA PRICE BTC NGN | "
    "OUIJA REMIND 6pm text | "
    "OUIJA TRANSLATE yoruba text | "
    "OUIJA MORE | "
    "OUIJA FORGET"
)

assert len(_HELP_TEXT) <= 160, f"HELP text too long: {len(_HELP_TEXT)} chars"


def handle_help() -> str:
    return _HELP_TEXT
