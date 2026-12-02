"""Tests for the live-knowledge layer (router, source chain, caps, NEWS).

All HTTP is mocked with respx — no real network calls.
"""

import os
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
import respx
from sqlmodel import Session, SQLModel, create_engine

os.environ.setdefault("LLM_BASE_URL", "https://api.cerebras.ai/v1")
os.environ.setdefault("LLM_API_KEY", "test-key")

import app.fresh as fr
from app.fresh import lookup, needs_fresh, search_query, today_line
from app.handlers.ask import OUTDATED_NOTE, handle_ask
from app.handlers.news import handle_news
from app.parser import parse_command

WIKI = "https://en.wikipedia.org/w/api.php"
GNEWS = "https://news.google.com/rss/search"
GDELT = "https://api.gdeltproject.org/api/v2/doc/doc"
TAVILY = "https://api.tavily.com/search"

RSS = b"""<?xml version="1.0"?><rss><channel>
<item><title>Super Eagles beat Ghana 2-1 - BBC</title>
<pubDate>Tue, 01 Dec 2026 18:00:00 GMT</pubDate><source url="https://bbc.com">BBC</source></item>
<item><title>Second story - Punch</title><pubDate>Tue, 01 Dec 2026 10:00:00 GMT</pubDate>
<source url="https://punchng.com">Punch</source></item>
</channel></rss>"""
EMPTY_RSS = b"<?xml version='1.0'?><rss><channel></channel></rss>"


@pytest.fixture(name="session")
def session_fixture():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    fr._cache.clear()
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    monkeypatch.setenv("TAVILY_DAILY_CAP", "30")
    yield
    fr._cache.clear()


def _llm(answer="ok", tokens=10):
    choice = MagicMock()
    choice.message.content = answer
    resp = MagicMock(choices=[choice])
    resp.usage.total_tokens = tokens
    llm = MagicMock()
    llm.chat.completions.create = AsyncMock(return_value=resp)
    return llm


def _client(router):
    return httpx.AsyncClient(transport=httpx.MockTransport(router.handler))


def _wiki_none(r):
    r.get(WIKI).mock(return_value=httpx.Response(200, json={"query": {"search": []}}))


# --------------------------------------------------------------------------
# Router
# --------------------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("q", [
    "latest news on Tinubu", "who won the match yesterday", "did anyone die today",
    "what happened to Davido", "election results in Ghana", "Arsenal score",
    "what is happening in Lagos right now",
])
async def test_router_strong_keywords(q):
    assert await needs_fresh(q) is True


@pytest.mark.asyncio
@pytest.mark.parametrize("q", [
    "what is the meaning of life", "tell me a joke", "how do I cook jollof",
    "price of bitcoin today", "what is the dollar rate today", "latest btc price",
])
async def test_router_not_fresh(q):
    assert await needs_fresh(q) is False


@pytest.mark.asyncio
async def test_router_ambiguous_uses_tiny_llm():
    yes, no = _llm("yes"), _llm("no")
    assert await needs_fresh("who is the president of France", yes, "m") is True
    assert await needs_fresh("who is the president of France", no, "m") is False
    kwargs = yes.chat.completions.create.call_args.kwargs
    assert kwargs["max_tokens"] <= 5


@pytest.mark.asyncio
async def test_router_ambiguous_llm_failure_is_not_fresh():
    llm = MagicMock()
    llm.chat.completions.create = AsyncMock(side_effect=RuntimeError("down"))
    assert await needs_fresh("who is the governor of Lagos", llm, "m") is False


def test_search_query_strips_filler():
    assert search_query("What is the latest news about Super Eagles?") == "super eagles"


def test_today_line_is_lagos_date():
    line = today_line()
    assert "Africa/Lagos" in line and str(fr.now_lagos().year) in line


# --------------------------------------------------------------------------
# Source chain order / usefulness
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_wikipedia_used_when_current(session):
    yr = fr.now_lagos().year
    with respx.MockRouter(assert_all_mocked=True) as r:
        r.get(WIKI, params={"list": "search"}).mock(return_value=httpx.Response(
            200, json={"query": {"search": [{"title": "Bola Tinubu"}]}}))
        r.get(WIKI, params={"prop": "extracts|info"}).mock(return_value=httpx.Response(
            200, json={"query": {"pages": {"1": {
                "extract": f"Bola Tinubu is president.\n== Presidency ==\nIn {yr} he did X.",
                "touched": f"{yr}-11-30T00:00:00Z"}}}}))
        res = await lookup("who is Tinubu today", session, _client(r))
    assert res.source == "wikipedia" and res.items[0].source == "Wikipedia"


@pytest.mark.asyncio
async def test_stale_wikipedia_falls_through_to_google_news(session):
    with respx.MockRouter(assert_all_mocked=True) as r:
        r.get(WIKI, params={"list": "search"}).mock(return_value=httpx.Response(
            200, json={"query": {"search": [{"title": "Old"}]}}))
        r.get(WIKI, params={"prop": "extracts|info"}).mock(return_value=httpx.Response(
            200, json={"query": {"pages": {"1": {"extract": "Something from 1999."}}}}))
        r.get(GNEWS).mock(return_value=httpx.Response(200, content=RSS))
        res = await lookup("super eagles latest", session, _client(r))
    assert res.source == "gnews"
    assert res.items[0].title == "Super Eagles beat Ghana 2-1"
    assert res.items[0].source == "BBC" and "2026" in res.items[0].date


@pytest.mark.asyncio
async def test_gdelt_backup_then_tavily_last(session):
    with respx.MockRouter(assert_all_mocked=True) as r:
        _wiki_none(r)
        r.get(GNEWS).mock(side_effect=httpx.ConnectTimeout("slow"))
        r.get(GDELT).mock(return_value=httpx.Response(200, json={"articles": []}))
        tv = r.post(TAVILY).mock(return_value=httpx.Response(200, json={"results": [
            {"title": "T1", "content": "snippet", "url": "https://www.reuters.com/x"}]}))
        res = await lookup("obscure thing news", session, _client(r))
    assert res.source == "tavily" and res.items[0].source == "Reuters"
    body = tv.calls[0].request
    import json
    sent = json.loads(body.content)
    assert sent["search_depth"] == "basic" and sent["max_results"] == 3
    assert body.headers["Authorization"] == "Bearer tvly-test"
    assert fr.tavily_used_today(session) == 1


@pytest.mark.asyncio
async def test_gdelt_answers_before_tavily(session):
    with respx.MockRouter(assert_all_mocked=True) as r:
        _wiki_none(r)
        r.get(GNEWS).mock(return_value=httpx.Response(200, content=EMPTY_RSS))
        r.get(GDELT).mock(return_value=httpx.Response(200, json={"articles": [
            {"title": "G1", "url": "https://www.aljazeera.com/a", "seendate": "20261201T100000Z"}]}))
        res = await lookup("thing news", session, _client(r))
    assert res.source == "gdelt" and res.items[0].source == "Al Jazeera"


@pytest.mark.asyncio
async def test_source_timeout_configured():
    c = fr._get_http()
    assert c.timeout.read == 6.0 and c.timeout.connect == 6.0


# --------------------------------------------------------------------------
# Cost guards
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_identical_lookup_cached(session):
    with respx.MockRouter(assert_all_mocked=True) as r:
        _wiki_none(r)
        g = r.get(GNEWS).mock(return_value=httpx.Response(200, content=RSS))
        c = _client(r)
        await lookup("super eagles news", session, c)
        await lookup("Super Eagles news?", session, c)
    assert g.call_count == 1


@pytest.mark.asyncio
async def test_cache_expires_after_15_min(session, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(fr.time, "monotonic", lambda: now[0])
    with respx.MockRouter(assert_all_mocked=True) as r:
        _wiki_none(r)
        g = r.get(GNEWS).mock(return_value=httpx.Response(200, content=RSS))
        c = _client(r)
        await lookup("super eagles news", session, c)
        now[0] += 901
        await lookup("super eagles news", session, c)
    assert g.call_count == 2


def _all_free_sources_empty(r):
    _wiki_none(r)
    r.get(GNEWS).mock(return_value=httpx.Response(200, content=EMPTY_RSS))
    r.get(GDELT).mock(return_value=httpx.Response(200, json={"articles": []}))


@pytest.mark.asyncio
async def test_tavily_daily_cap(session, monkeypatch):
    monkeypatch.setenv("TAVILY_DAILY_CAP", "2")
    with respx.MockRouter(assert_all_mocked=True) as r:
        _all_free_sources_empty(r)
        tv = r.post(TAVILY).mock(return_value=httpx.Response(200, json={"results": []}))
        c = _client(r)
        for i in range(3):
            res = await lookup(f"query number {i} news", session, c)
    assert tv.call_count == 2
    assert res.source == "none" and res.tavily_blocked


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [429, 432, 433])
async def test_tavily_credit_errors_skip_to_llm_only(session, status):
    with respx.MockRouter(assert_all_mocked=True) as r:
        _all_free_sources_empty(r)
        r.post(TAVILY).mock(return_value=httpx.Response(status, text="limit"))
        res = await lookup("anything news", session, _client(r))
    assert res.source == "none" and res.tavily_blocked and not res.useful


@pytest.mark.asyncio
async def test_no_tavily_key_skips_tavily(session, monkeypatch):
    monkeypatch.delenv("TAVILY_API_KEY")
    with respx.MockRouter(assert_all_mocked=True) as r:
        _all_free_sources_empty(r)      # no Tavily route: a call would fail
        res = await lookup("anything news", session, _client(r))
    assert res.source == "none"


# --------------------------------------------------------------------------
# ASK integration
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_ask_always_injects_date(session):
    llm = _llm("The spirits say yes.")
    await handle_ask("tell me a joke", "h1", session, llm=llm)
    system = llm.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert "Africa/Lagos" in system and str(fr.now_lagos().year) in system


@pytest.mark.asyncio
async def test_ask_fresh_answers_from_results_with_source(session):
    llm = _llm("The Super Eagles beat Ghana 2-1 on 1 Dec.")
    with respx.MockRouter(assert_all_mocked=True) as r:
        _wiki_none(r)
        r.get(GNEWS).mock(return_value=httpx.Response(200, content=RSS))
        answer, _ = await handle_ask("super eagles latest result", "h2", session,
                                     llm=llm, http=_client(r))
    system = llm.chat.completions.create.call_args.kwargs["messages"][0]["content"]
    assert "Super Eagles beat Ghana 2-1" in system and "Answer ONLY from these" in system
    assert answer.endswith("via BBC")
    assert len(answer) <= 306


@pytest.mark.asyncio
async def test_ask_fresh_keeps_model_via_and_fits_two_sms(session):
    long = ("word " * 120).strip() + " via BBC"
    llm = _llm(long)
    with respx.MockRouter(assert_all_mocked=True) as r:
        _wiki_none(r)
        r.get(GNEWS).mock(return_value=httpx.Response(200, content=RSS))
        answer, _ = await handle_ask("latest news eagles", "h3", session,
                                     llm=llm, http=_client(r))
    assert answer.endswith("via BBC") and len(answer) <= 300
    assert answer.count("via BBC") == 1


@pytest.mark.asyncio
async def test_ask_nothing_found_is_llm_only_with_outdated_note(session):
    llm = _llm("He was a footballer.")
    with respx.MockRouter(assert_all_mocked=True) as r:
        _all_free_sources_empty(r)
        r.post(TAVILY).mock(return_value=httpx.Response(432, text="credits"))
        answer, _ = await handle_ask("what happened to Someone today", "h4", session,
                                     llm=llm, http=_client(r))
    assert answer.endswith(OUTDATED_NOTE)


@pytest.mark.asyncio
async def test_ask_news_mentioning_money_not_replaced_by_price_redirect(session):
    llm = _llm("Govt signs $5bn rail deal, says report.")
    with respx.MockRouter(assert_all_mocked=True) as r:
        _wiki_none(r)
        r.get(GNEWS).mock(return_value=httpx.Response(200, content=RSS))
        answer, _ = await handle_ask("latest news on the rail deal", "h5", session,
                                     llm=llm, http=_client(r))
    assert "$5bn" in answer


@pytest.mark.asyncio
async def test_ask_price_question_never_searches(session):
    llm = _llm("Text OUIJA PRICE BTC.")
    with respx.MockRouter(assert_all_mocked=True) as r:   # no routes → any call fails
        await handle_ask("what is the bitcoin price today", "h6", session,
                         llm=llm, http=_client(r))


# --------------------------------------------------------------------------
# NEWS command
# --------------------------------------------------------------------------

def test_parse_news_command():
    assert parse_command("NEWS super eagles") == ("NEWS", {"topic": "super eagles"})
    assert parse_command("news Lagos traffic") == ("NEWS", {"topic": "Lagos traffic"})


@pytest.mark.parametrize("text", ["dollar rate today", "naira rate", "what's the exchange rate"])
def test_rate_questions_route_to_price(text):
    assert parse_command(text) == ("PRICE", {"symbol": "USDT", "currency": "NGN"})


@pytest.mark.asyncio
async def test_news_skips_wikipedia_and_summarises(session):
    llm = _llm("Super Eagles beat Ghana 2-1 last night.")
    with respx.MockRouter(assert_all_mocked=True) as r:   # no Wikipedia route mocked
        r.get(GNEWS).mock(return_value=httpx.Response(200, content=RSS))
        answer, _ = await handle_news("super eagles", session, llm=llm, http=_client(r))
    assert answer == "Super Eagles beat Ghana 2-1 last night. via BBC"


@pytest.mark.asyncio
async def test_news_nothing_found(session):
    llm = _llm("unused")
    with respx.MockRouter(assert_all_mocked=True) as r:
        r.get(GNEWS).mock(return_value=httpx.Response(200, content=EMPTY_RSS))
        r.get(GDELT).mock(return_value=httpx.Response(200, json={"articles": []}))
        r.post(TAVILY).mock(return_value=httpx.Response(200, json={"results": []}))
        answer, _ = await handle_news("zzqx", session, llm=llm, http=_client(r))
    assert answer == "The spirits found nothing recent on zzqx."
    llm.chat.completions.create.assert_not_called()


def test_help_lists_news_and_fits_one_segment():
    from app.handlers.help import handle_help
    h = handle_help()
    assert "NEWS" in h and len(h) <= 160


def test_fit_fresh_no_source_on_nothing_found():
    from app.handlers.ask import _fit_fresh
    assert _fit_fresh("The spirits found nothing recent on X.", "Wikipedia") == \
        "The spirits found nothing recent on X."
    assert _fit_fresh("The spirits found nothing recent on X. via BBC", "BBC") == \
        "The spirits found nothing recent on X."


def test_fit_fresh_normalises_smart_quotes_to_gsm7():
    from app.handlers.ask import _fit_fresh
    from app.sms_guard import is_gsm7
    out = _fit_fresh("Kane’s “big” night — wow…", "BBC")
    assert out == "Kane's \"big\" night - wow... via BBC" and is_gsm7(out)


def test_user_agent_has_contact_url():
    assert "https://" in fr.UA   # Wikimedia robot policy (403 otherwise)
