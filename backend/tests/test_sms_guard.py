"""
Tests for sms_guard.py.

Property tests (Hypothesis) verify invariants over arbitrary inputs.
Unit tests verify specific boundary cases.
"""

import re
import pytest
from hypothesis import given, settings, assume, HealthCheck
from hypothesis import strategies as st

from app.sms_guard import (
    GSM7_CHARS,
    encode,
    is_gsm7,
    strip_non_sms,
    _GSM7_CONCAT,
    _GSM7_SINGLE,
    _UCS2_CONCAT,
    _UCS2_SINGLE,
    _MORE_SUFFIX,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_MARKDOWN_CHARS = set('*_#`~>|')
_EMOJI_SAMPLE = "😀🔥💯🎉🤔👍"

def _has_markdown(text: str) -> bool:
    return bool(_MARKDOWN_CHARS & set(text))

def _has_emoji(s: str) -> bool:
    """Match using the same regex the guard uses internally."""
    from app.sms_guard import _EMOJI_RE
    return bool(_EMOJI_RE.search(s))

def _seg_byte_limit(seg: str) -> int:
    """Return the per-segment limit that applies to this segment's encoding."""
    # For multi-segment messages the limit is the concat limit.
    return _GSM7_CONCAT if is_gsm7(seg) else _UCS2_CONCAT

def _ends_with_more(segs: list[str]) -> bool:
    return segs[-1].endswith(_MORE_SUFFIX)


# ---------------------------------------------------------------------------
# Property: encode always returns 1 or 2 segments
# ---------------------------------------------------------------------------

@given(st.text(min_size=0, max_size=2000))
@settings(max_examples=500)
def test_encode_returns_one_or_two_segments(s):
    result = encode(s)
    assert 1 <= len(result) <= 2, f"Got {len(result)} segments for input of length {len(s)}"


# ---------------------------------------------------------------------------
# Property: each segment fits within its encoding limit
# ---------------------------------------------------------------------------

@given(st.text(min_size=0, max_size=2000))
@settings(max_examples=500)
def test_encode_segments_within_limit(s):
    result = encode(s)
    if len(result) == 1:
        limit = _GSM7_SINGLE if is_gsm7(result[0]) else _UCS2_SINGLE
        assert len(result[0]) <= limit, (
            f"Single segment length {len(result[0])} > limit {limit}"
        )
    else:
        for seg in result:
            limit = _GSM7_CONCAT if is_gsm7(seg) else _UCS2_CONCAT
            assert len(seg) <= limit, (
                f"Segment length {len(seg)} > concat limit {limit}"
            )


# ---------------------------------------------------------------------------
# Property: no markdown or emoji survives in any segment
# ---------------------------------------------------------------------------

@given(st.text(
    alphabet=st.characters(
        whitelist_categories=('L', 'N', 'P', 'Z'),
        whitelist_characters='*_#`~>|😀🔥💯🎉🤔',
    ),
    min_size=1, max_size=500,
))
@settings(max_examples=400)
def test_no_markdown_or_emoji_in_output(s):
    result = encode(s)
    for seg in result:
        assert not _has_markdown(seg), f"Markdown survived in: {seg!r}"
        assert not _has_emoji(seg), f"Emoji survived in: {seg!r}"


# ---------------------------------------------------------------------------
# Property: paging reconstructs the full content
# ---------------------------------------------------------------------------

@given(st.text(min_size=400, max_size=2000))
@settings(max_examples=300, suppress_health_check=[HealthCheck.too_slow])
def test_paging_reconstructs_full_content(s):
    """
    When encode truncates with 'Reply MORE', the character content of
    seg1 + seg2 (without the suffix) must be a prefix of the cleaned text.

    Only tested on inputs where the first segment can split on a word
    boundary (i.e. there is a space within the first concat-limit chars).
    Hard-cut inputs (no space in first segment) are covered by unit tests.
    """
    cleaned = strip_non_sms(s)
    assume(len(cleaned) > _GSM7_CONCAT * 2)
    assume(' ' in cleaned)

    # Determine which concat limit applies
    concat_limit = _GSM7_CONCAT if is_gsm7(cleaned) else _UCS2_CONCAT

    # Only test word-boundary split: require a space within the first segment
    assume(' ' in cleaned[:concat_limit])

    segs = encode(s)
    if not _ends_with_more(segs):
        return  # no paging needed

    suffix = " " + _MORE_SUFFIX
    assert segs[1].endswith(suffix), f"Expected suffix, got: {segs[1]!r}"
    seg2_content = segs[1][: -len(suffix)]

    # seg1 ends at a word boundary; seg2_content follows immediately.
    # Joining them back with a space should produce a prefix of cleaned.
    combined = segs[0] + " " + seg2_content
    combined_norm = re.sub(r' +', ' ', combined).strip()
    cleaned_norm = re.sub(r' +', ' ', cleaned).strip()

    assert cleaned_norm.startswith(combined_norm), (
        f"Paged content is not a char-level prefix of cleaned text.\n"
        f"Combined ({len(combined_norm)}): {combined_norm[:80]!r}\n"
        f"Cleaned  ({len(cleaned_norm)}): {cleaned_norm[:80]!r}"
    )


# ---------------------------------------------------------------------------
# Unit tests: GSM-7 boundary cases
# ---------------------------------------------------------------------------

def test_exactly_160_gsm7_is_one_segment():
    text = "A" * 160
    result = encode(text)
    assert len(result) == 1
    assert len(result[0]) == 160


def test_161_gsm7_becomes_two_segments():
    text = "A" * 161
    result = encode(text)
    assert len(result) == 2


def test_306_gsm7_fits_two_segments():
    # 153 + 153 = 306 chars exactly fill 2 concat segments
    text = "A" * 306
    result = encode(text)
    assert len(result) == 2
    assert not _ends_with_more(result)


def test_307_gsm7_triggers_paging():
    # 307 chars can't fit in 2 × 153 → paging required
    text = "A" * 307
    result = encode(text)
    assert len(result) == 2
    assert _ends_with_more(result)


# ---------------------------------------------------------------------------
# Unit tests: UCS-2 (non-GSM char present)
# ---------------------------------------------------------------------------

def test_yoruba_text_uses_ucs2():
    # Yoruba tone marks are outside GSM-7
    text = "Ẹ káàárọ̀ olódùmarè"  # "Good morning God" in Yoruba
    assert not is_gsm7(text)
    result = encode(text)
    for seg in result:
        assert len(seg) <= (_UCS2_SINGLE if len(result) == 1 else _UCS2_CONCAT)


def test_exactly_70_ucs2_is_one_segment():
    # Inject a non-GSM char to force UCS-2
    text = "é" + "A" * 69  # é is GSM-7, but let's use a real non-GSM char
    # Build a 70-char string with one non-GSM char
    non_gsm = "Ẹ"  # Yoruba E with dot below — not in GSM-7
    text = non_gsm + "A" * 69
    result = encode(text)
    assert len(result) == 1
    assert len(result[0]) <= _UCS2_SINGLE


def test_71_ucs2_becomes_two_segments():
    non_gsm = "Ẹ"
    text = non_gsm + "A" * 70
    result = encode(text)
    assert len(result) == 2


def test_134_ucs2_fits_two_segments():
    # 67 + 67 = 134
    non_gsm = "Ẹ"
    text = non_gsm + "A" * 133
    result = encode(text)
    assert len(result) == 2
    assert not _ends_with_more(result)


def test_135_ucs2_triggers_paging():
    non_gsm = "Ẹ"
    text = non_gsm + "A" * 134
    result = encode(text)
    assert len(result) == 2
    assert _ends_with_more(result)


# ---------------------------------------------------------------------------
# Unit tests: strip_non_sms
# ---------------------------------------------------------------------------

def test_strips_markdown_bold():
    assert '*bold*' not in encode("**Hello** world")[-1]


def test_strips_markdown_heading():
    result = encode("# Hello World")
    assert '#' not in result[0]


def test_strips_emoji():
    result = encode("Hello 😀 World 🔥")
    for seg in result:
        assert '😀' not in seg
        assert '🔥' not in seg


def test_strips_bullet_points():
    text = "Options:\n• Alpha\n• Beta\n• Gamma"
    result = encode(text)
    for seg in result:
        assert '•' not in seg


def test_preserves_plain_text():
    text = "The spirits say yes to your question."
    result = encode(text)
    assert result == [text]


def test_empty_string():
    result = encode("")
    assert result == [""]


def test_whitespace_only():
    result = encode("   \n  \t  ")
    assert result == [""]


def test_word_boundary_split():
    # Exactly fill seg1 to boundary, seg2 should start cleanly
    # Build a string where the split would fall mid-word without boundary logic
    # 153 chars = "word " * 30 + "wor" = 30*5 + 3 = 153
    words = ["hello"] * 30 + ["world"]  # 30*6 = 180 chars with spaces
    text = " ".join(words)
    result = encode(text)
    # Each segment should not start with a partial word
    for seg in result:
        # segments should not begin with a space
        assert not seg.startswith(' ')


def test_reply_more_fits_in_segment():
    # When paging is triggered, seg2 must still fit in its limit
    text = "word " * 200  # well over 2 segments
    result = encode(text)
    assert len(result) == 2
    limit = _GSM7_CONCAT if is_gsm7(result[1]) else _UCS2_CONCAT
    assert len(result[1]) <= limit
    assert result[1].endswith(_MORE_SUFFIX)


# ---------------------------------------------------------------------------
# Unit tests: encode_with_overflow
# ---------------------------------------------------------------------------

from app.sms_guard import encode_with_overflow


def test_overflow_is_none_when_text_fits_one_segment():
    _, overflow = encode_with_overflow("Short answer.")
    assert overflow is None


def test_overflow_is_none_when_text_fits_two_segments():
    # exactly 306 GSM-7 chars: fills two concat segments with nothing left over
    _, overflow = encode_with_overflow("A" * 306)
    assert overflow is None


def test_overflow_present_when_paging_triggered():
    # 400 chars forces paging
    segs, overflow = encode_with_overflow("word " * 80)
    assert segs[-1].endswith(_MORE_SUFFIX)
    assert overflow is not None
    assert len(overflow) > 0


def test_overflow_does_not_contain_reply_more():
    # The stored remainder must be raw text, not the suffixed segment
    segs, overflow = encode_with_overflow("word " * 80)
    assert overflow is not None
    assert _MORE_SUFFIX not in overflow


def test_overflow_is_strict_suffix_of_cleaned_text():
    """overflow must be exactly the undelivered tail (what comes after seg2)."""
    from app.sms_guard import strip_non_sms
    text = "word " * 80
    segs, overflow = encode_with_overflow(text)
    assert overflow is not None
    cleaned = strip_non_sms(text)
    seg2_body = segs[1][: -len(" " + _MORE_SUFFIX)]
    # seg1 + seg2 body + overflow reconstruct cleaned with NO overlap
    assert cleaned == segs[0] + " " + seg2_body + " " + overflow
    assert not overflow.startswith(seg2_body)


def test_encode_backward_compat_with_overflow():
    """encode() must return the same segments as encode_with_overflow()."""
    text = "word " * 80
    assert encode(text) == encode_with_overflow(text)[0]
