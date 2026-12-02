"""Tests for command parser."""

import pytest
from app.parser import parse_command


def test_ask_explicit():
    cmd, kw = parse_command("ask what is life")
    assert cmd == "ASK"
    assert kw["question"] == "what is life"


def test_ask_explicit_uppercase():
    cmd, kw = parse_command("ASK What is life?")
    assert cmd == "ASK"
    assert "What is life?" in kw["question"]


def test_free_text_falls_through_to_ask():
    cmd, kw = parse_command("What is life?")
    assert cmd == "ASK"
    assert kw["question"] == "What is life?"


def test_more():
    assert parse_command("MORE") == ("MORE", {})
    assert parse_command("more") == ("MORE", {})
    assert parse_command("  more  ") == ("MORE", {})


def test_help():
    assert parse_command("HELP") == ("HELP", {})
    assert parse_command("help") == ("HELP", {})


def test_forget():
    assert parse_command("FORGET") == ("FORGET", {})
    assert parse_command("forget") == ("FORGET", {})


def test_price_symbol_only_defaults_usd():
    cmd, kw = parse_command("PRICE BTC")
    assert cmd == "PRICE"
    assert kw["symbol"] == "BTC"
    assert kw["currency"] == "USD"


def test_price_with_ngn():
    cmd, kw = parse_command("PRICE BTC NGN")
    assert cmd == "PRICE"
    assert kw["symbol"] == "BTC"
    assert kw["currency"] == "NGN"


def test_price_lowercase_symbol():
    cmd, kw = parse_command("price eth")
    assert cmd == "PRICE"
    assert kw["symbol"] == "ETH"
    assert kw["currency"] == "USD"


def test_price_lowercase_currency():
    cmd, kw = parse_command("price sol ngn")
    assert cmd == "PRICE"
    assert kw["currency"] == "NGN"


def test_translate_yoruba():
    cmd, kw = parse_command("TRANSLATE yoruba Good morning")
    assert cmd == "TRANSLATE"
    assert kw["lang"] == "yoruba"
    assert kw["text"] == "Good morning"


def test_translate_igbo():
    cmd, kw = parse_command("translate igbo How are you?")
    assert cmd == "TRANSLATE"
    assert kw["lang"] == "igbo"


def test_translate_hausa():
    cmd, kw = parse_command("TRANSLATE hausa Welcome")
    assert cmd == "TRANSLATE"
    assert kw["lang"] == "hausa"


def test_translate_pidgin():
    cmd, kw = parse_command("translate pidgin I am fine")
    assert cmd == "TRANSLATE"
    assert kw["lang"] == "pidgin"


def test_remind_simple_time():
    cmd, kw = parse_command("REMIND 6pm pick up kids")
    assert cmd == "REMIND"
    assert "6pm" in kw["time_str"] or "6" in kw["time_str"]
    assert "pick up kids" in kw["text"]


def test_remind_in_n_hours():
    cmd, kw = parse_command("REMIND in 2 hours call doctor")
    assert cmd == "REMIND"
    assert kw["text"] == "call doctor"


def test_remind_tomorrow():
    cmd, kw = parse_command("REMIND tomorrow 8am take medicine")
    assert cmd == "REMIND"
    assert "take medicine" in kw["text"]


def test_unknown_translate_lang_falls_to_ask():
    # "swahili" is not in the supported list → falls through to ASK
    cmd, _ = parse_command("TRANSLATE swahili Hello")
    assert cmd == "ASK"


def test_remind_no_text_falls_to_ask():
    # Only a time, no reminder text → can't parse → falls to ASK
    cmd, _ = parse_command("REMIND 6pm")
    assert cmd == "ASK"


import pytest as _pytest


@_pytest.mark.parametrize("text,symbol,currency", [
    ("price of bitcoin", "BTC", "USD"),
    ("how much is btc", "BTC", "USD"),
    ("how much is btc?", "BTC", "USD"),
    ("gold price", "PAXG", "USD"),
    ("dollar to naira", "USDT", "NGN"),
    ("price of eth in ngn", "ETH", "NGN"),
    ("PRICE GOLD", "PAXG", "USD"),
    ("PRICE bitcoin", "BTC", "USD"),
])
def test_natural_language_price_intent(text, symbol, currency):
    assert parse_command(text) == ("PRICE", {"symbol": symbol, "currency": currency})


@_pytest.mark.parametrize("text", [
    "how much is rent?",
    "how much is love",
    "what is the meaning of life",
])
def test_non_asset_questions_stay_ask(text):
    assert parse_command(text)[0] == "ASK"
