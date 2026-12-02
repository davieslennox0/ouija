"""Tests for the inbound SMS filter and HELP text."""

import os
import pytest

# Set env before importing app modules
os.environ["GATEWAY_NUMBERS"] = "+2348134300712"
os.environ["GATEWAY_SIM"] = "2"

from app.main import _should_ignore, _is_e164
from app.handlers.help import handle_help, _HELP_TEXT


# ---------------------------------------------------------------------------
# E.164 detection
# ---------------------------------------------------------------------------

def test_e164_valid():
    assert _is_e164("+2348012345678") is True

def test_e164_valid_short():
    assert _is_e164("+1234567") is True

def test_e164_alphanumeric_rejected():
    assert _is_e164("AIRTEL") is False

def test_e164_mtn_rejected():
    assert _is_e164("MTN") is False

def test_e164_bank_sender_rejected():
    assert _is_e164("GTBANK") is False

def test_e164_no_plus_rejected():
    assert _is_e164("2348012345678") is False

def test_e164_mixed_rejected():
    assert _is_e164("+234ABC5678") is False


# ---------------------------------------------------------------------------
# _should_ignore
# ---------------------------------------------------------------------------

def test_ignore_own_gateway_number():
    ignore, reason = _should_ignore("+2348134300712", 2)
    assert ignore is True
    assert "gateway" in reason.lower()

def test_ignore_alphanumeric_sender_airtel():
    ignore, reason = _should_ignore("AIRTEL", 2)
    assert ignore is True
    assert "E.164" in reason

def test_ignore_alphanumeric_sender_mtn():
    ignore, reason = _should_ignore("MTN", 2)
    assert ignore is True

def test_ignore_bank_sender():
    ignore, reason = _should_ignore("ZENITH", 2)
    assert ignore is True

def test_ignore_wrong_sim_slot():
    # SIM 1 (Airtel) — should be ignored; we only process SIM 2 (MTN)
    ignore, reason = _should_ignore("+2348012345678", 1)
    assert ignore is True
    assert "simNumber" in reason or "SIM" in reason

def test_ignore_none_sim_when_gateway_sim_set():
    ignore, reason = _should_ignore("+2348012345678", None)
    assert ignore is True

def test_allow_valid_e164_correct_sim():
    ignore, reason = _should_ignore("+2348012345678", 2)
    assert ignore is False
    assert reason == ""

def test_allow_international_number_correct_sim():
    ignore, reason = _should_ignore("+447911123456", 2)
    assert ignore is False

def test_allow_when_gateway_sim_unset(monkeypatch):
    monkeypatch.setenv("GATEWAY_SIM", "")
    from app.main import _gateway_sim
    assert _gateway_sim() is None
    # Any SIM accepted when GATEWAY_SIM not configured
    ignore, _ = _should_ignore("+2348012345678", 1)
    assert ignore is False


# ---------------------------------------------------------------------------
# HELP text — no angle brackets, fits one segment
# ---------------------------------------------------------------------------

def test_help_no_angle_brackets():
    assert "<" not in _HELP_TEXT
    assert ">" not in _HELP_TEXT

def test_help_fits_one_segment():
    assert len(_HELP_TEXT) <= 160

def test_help_contains_key_commands():
    text = _HELP_TEXT.upper()
    for cmd in ["OUIJA", "PRICE", "REMIND", "TRANSLATE", "MORE", "FORGET"]:
        assert cmd in text
