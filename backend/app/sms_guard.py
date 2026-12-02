"""
sms_guard.py — SMS length guard.

Pure module: no I/O, no side effects. Only stdlib imports.

Public API
----------
encode(text: str) -> list[str]
    Strips non-SMS content, detects encoding, splits into at most 2 segments
    on word boundaries. Appends "Reply MORE" to the final segment when the
    full text does not fit in 2 segments.

encode_with_overflow(text: str) -> tuple[list[str], str | None]
    Same as encode(), but also returns the full unsent remainder when paging
    is triggered, or None when everything fits.  Use the remainder as the
    value to store for a subsequent MORE request.
"""

import re
import unicodedata

# ---------------------------------------------------------------------------
# GSM-7 basic character set (GSM 03.38 §6.2.1)
# ---------------------------------------------------------------------------
_GSM7_BASIC = (
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ !\"#¤%&'()*+,-./"
    "0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "ÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyz"
    "äöñüà"
)
GSM7_CHARS: frozenset = frozenset(_GSM7_BASIC)

# GSM-7 extended characters count as 2 chars each but we treat them as single
# chars for segment-length calculation (conservative: we don't use the escape).
_GSM7_EXTENDED = frozenset("^{}\\[~]|€")

# ---------------------------------------------------------------------------
# Limits
# ---------------------------------------------------------------------------
_GSM7_SINGLE = 160
_GSM7_CONCAT = 153   # per segment when >1 segment
_UCS2_SINGLE = 70
_UCS2_CONCAT = 67    # per segment when >1 segment

_MORE_SUFFIX = "Reply MORE"

# ---------------------------------------------------------------------------
# Markdown / emoji stripping
# ---------------------------------------------------------------------------

# Markdown symbols to remove
_MARKDOWN_RE = re.compile(r'[*_#`~>|]')

# Unicode emoji: covers Emoticons, Misc Symbols, Transport, Supplemental, and
# all Symbols / Pictographs blocks including Symbols Extended-B (🯰 etc.)
_EMOJI_RE = re.compile(
    "["
    "\U0001F600-\U0001F64F"   # emoticons
    "\U0001F300-\U0001F5FF"   # misc symbols & pictographs
    "\U0001F680-\U0001F6FF"   # transport & map symbols
    "\U0001F700-\U0001F77F"   # alchemical symbols
    "\U0001F780-\U0001F7FF"   # geometric shapes extended
    "\U0001F800-\U0001F8FF"   # supplemental arrows-C
    "\U0001F900-\U0001F9FF"   # supplemental symbols & pictographs
    "\U0001FA00-\U0001FA6F"   # chess symbols
    "\U0001FA70-\U0001FAFF"   # symbols & pictographs extended-A
    "\U0001FB00-\U0001FBFF"   # symbols for legacy computing (incl. 🯰 U+1FBF0)
    "\U00002702-\U000027B0"   # dingbats
    "\U000024C2-\U0001F251"   # enclosed characters
    "\U0000200D"              # zero-width joiner
    "\U0000FE0F"              # variation selector-16
    "]+",
    flags=re.UNICODE,
)

# Bullet / list symbols that look like markdown
_BULLET_RE = re.compile(r'^\s*[•·▪▸►◦‣⁃]\s*', re.MULTILINE)


def strip_non_sms(text: str) -> str:
    """Remove markdown, emoji, bullets, control chars, and non-ASCII whitespace.
    Collapse all remaining whitespace into single spaces."""
    text = _EMOJI_RE.sub('', text)
    text = _MARKDOWN_RE.sub('', text)
    text = _BULLET_RE.sub('', text)
    # Remove C0/C1 control chars (keep HT \x09, LF \x0a, CR \x0d)
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', '', text)
    # Normalise all Unicode whitespace variants (\xa0, \u2009, etc.) to space
    text = re.sub(r'[^\S\n\r ]+', ' ', text)
    # Collapse all runs of whitespace (space, tab, CR, LF) into single space
    text = re.sub(r'[ \t\r\n]+', ' ', text)
    return text.strip()


# ---------------------------------------------------------------------------
# Encoding detection
# ---------------------------------------------------------------------------

def is_gsm7(text: str) -> bool:
    """Return True if every character in text is in the GSM-7 basic charset."""
    return all(c in GSM7_CHARS for c in text)


# ---------------------------------------------------------------------------
# Word-boundary splitter
# ---------------------------------------------------------------------------

def _split_words(text: str, limit: int) -> tuple[str, str]:
    """
    Split *text* into (head, tail) where head fits within *limit* chars,
    splitting only on space boundaries. If the first word alone exceeds
    the limit, it is hard-cut at the limit.
    """
    if len(text) <= limit:
        return text, ""
    # find the last space at or before position limit
    cut = text.rfind(' ', 0, limit + 1)
    if cut <= 0:
        # no space found — hard cut
        return text[:limit], text[limit:]
    return text[:cut], text[cut + 1:]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def encode(text: str) -> list[str]:
    """
    Encode *text* for SMS delivery.

    Steps:
    1. Strip markdown, emoji, bullets.
    2. Detect GSM-7 vs UCS-2.
    3. If the cleaned text fits in one segment → return [text].
    4. Otherwise split into at most 2 segments on word boundaries.
    5. If the full text doesn't fit in 2 segments, truncate at a word
       boundary and append "Reply MORE" to segment 2.

    Returns a list of 1 or 2 non-empty strings.
    """
    segments, _ = encode_with_overflow(text)
    return segments


def encode_with_overflow(text: str) -> tuple[list[str], str | None]:
    """
    Same as encode(), but also returns the full unsent remainder when paging
    is triggered, or None when the whole text fits in the returned segments.

    The remainder is the cleaned text that starts after segment 2 (i.e. only
    text that was not delivered); it has not been truncated or suffixed.  Pass it to save_pages() so that a later MORE
    request re-encodes and delivers it in full.
    """
    cleaned = strip_non_sms(text)
    if not cleaned:
        return [""], None

    gsm = is_gsm7(cleaned)
    single_limit = _GSM7_SINGLE if gsm else _UCS2_SINGLE
    concat_limit = _GSM7_CONCAT if gsm else _UCS2_CONCAT

    # Fits in a single segment?
    if len(cleaned) <= single_limit:
        return [cleaned], None

    # Need at least 2 segments — use concat limits.
    seg1_text, remainder = _split_words(cleaned, concat_limit)

    if not remainder:
        return [seg1_text], None

    # Can the remainder fit in segment 2 without paging?
    if len(remainder) <= concat_limit:
        return [seg1_text, remainder], None

    # Remainder overflows segment 2: truncate seg2 and append "Reply MORE".
    # Store only the undelivered tail so MORE can deliver it.
    suffix = " " + _MORE_SUFFIX
    available = concat_limit - len(suffix)
    seg2_text, rest = _split_words(remainder, available)
    seg2 = (seg2_text + suffix).strip()

    # Only text NOT yet delivered goes to MORE — otherwise seg2's text would
    # be re-sent at the start of the next reply.
    return [seg1_text, seg2], (rest or None)
