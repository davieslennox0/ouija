"""Tests for trigger word gate and shortcode filter."""

import os
import pytest

os.environ["TRIGGER_WORD"] = "OUIJA"
os.environ["GATEWAY_NUMBERS"] = "+2348134300712"
os.environ["GATEWAY_SIM"] = "2"
os.environ["GATEWAY_SIM"] = "2"

from app.main import _extract_trigger, _is_e164, _should_ignore


# ---------------------------------------------------------------------------
# _extract_trigger
# ---------------------------------------------------------------------------

def test_trigger_exact_uppercase():
    triggered, rest = _extract_trigger("OUIJA HELP")
    assert triggered is True
    assert rest == "HELP"

def test_trigger_lowercase():
    triggered, rest = _extract_trigger("ouija help")
    assert triggered is True
    assert rest == "help"

def test_trigger_mixed_case():
    triggered, rest = _extract_trigger("Ouija PRICE BTC")
    assert triggered is True
    assert rest == "PRICE BTC"

def test_trigger_with_question():
    triggered, rest = _extract_trigger("OUIJA What is the meaning of life?")
    assert triggered is True
    assert rest == "What is the meaning of life?"

def test_trigger_alone_returns_empty_remainder():
    triggered, rest = _extract_trigger("OUIJA")
    assert triggered is True
    assert rest == ""

def test_trigger_alone_with_whitespace():
    triggered, rest = _extract_trigger("  OUIJA  ")
    assert triggered is True

def test_trigger_more():
    triggered, rest = _extract_trigger("OUIJA MORE")
    assert triggered is True
    assert rest == "MORE"

def test_trigger_forget():
    triggered, rest = _extract_trigger("OUIJA FORGET")
    assert triggered is True
    assert rest == "FORGET"

def test_no_trigger_plain_text():
    triggered, _ = _extract_trigger("What is life?")
    assert triggered is False

def test_no_trigger_partial_match():
    # "OUIJAX" does not start with "OUIJA " or equal "OUIJA"
    triggered, _ = _extract_trigger("OUIJAX help")
    assert triggered is False

def test_no_trigger_empty():
    triggered, _ = _extract_trigger("")
    assert triggered is False

def test_no_trigger_other_word():
    triggered, _ = _extract_trigger("HELP")
    assert triggered is False

def test_trigger_strips_extra_spaces():
    triggered, rest = _extract_trigger("OUIJA   PRICE ETH")
    assert triggered is True
    assert rest == "PRICE ETH"


# ---------------------------------------------------------------------------
# Shortcode / alphanumeric sender rejection (via _is_e164 / _should_ignore)
# ---------------------------------------------------------------------------

def test_shortcode_5_digits_rejected():
    assert _is_e164("12345") is False

def test_shortcode_6_digits_rejected():
    assert _is_e164("123456") is False

def test_shortcode_with_plus_rejected():
    # +12345 is only 5 digits — below minimum
    assert _is_e164("+12345") is False

def test_full_number_7_digits_accepted():
    assert _is_e164("+1234567") is True

def test_should_ignore_shortcode():
    ignore, reason = _should_ignore("12345", 2)
    assert ignore is True

def test_should_ignore_alphanumeric_even_if_would_trigger():
    # Even if someone spoofs AIRTEL as sender, we reject before trigger check
    ignore, reason = _should_ignore("AIRTEL", 2)
    assert ignore is True


# ---------------------------------------------------------------------------
# Integration: trigger + filter interaction
# ---------------------------------------------------------------------------

def test_no_trigger_message_with_valid_sender_still_ignored():
    """Valid E.164, correct SIM, but no trigger word — should not be processed."""
    # This is tested at the main.py level; here we just verify _extract_trigger
    triggered, _ = _extract_trigger("What is the weather?")
    assert triggered is False

def test_trigger_word_configurable(monkeypatch):
    monkeypatch.setenv("TRIGGER_WORD", "SPIRITS")
    triggered, rest = _extract_trigger("SPIRITS HELP")
    assert triggered is True
    assert rest == "HELP"
    # Old trigger no longer works
    triggered2, _ = _extract_trigger("OUIJA HELP")
    assert triggered2 is False
