"""ASK handler — LLM free-text answer with rolling memory context."""

import os
import logging
import re
from typing import Optional

from openai import AsyncOpenAI
from sqlmodel import Session

import httpx

from app.fresh import (
    FreshResult, format_context, is_price_question, lookup, needs_fresh,
    today_line, top_source,
)
from app.memory import get_context, save_turn

logger = logging.getLogger(__name__)

OUTDATED_NOTE = "(The spirits' knowledge may be outdated.)"
NOTHING_RECENT = "The spirits found nothing recent on that."
_FRESH_MAX = 300  # chars incl. source — keeps a GSM-7 reply within 2 SMS

FRESH_INSTRUCTIONS = (
    " LIVE RESULTS MODE: the search results below were fetched just now and "
    "override the rule that the spirits cannot see news. Answer ONLY from these "
    "results; if they do not answer the question, say the spirits found nothing "
    "recent on it. Never add facts that are not in the results. Mention dates "
    "when relevant. Keep the whole answer under 260 characters, plain text, and "
    "end with a short source like 'via BBC' using the source of the result you used."
)

STALE_INSTRUCTIONS = (
    " This question is about recent or current events and no live results were "
    "available. Answer in one or two short sentences from what you knew at "
    "training time, and do not present it as current."
)


_SMART = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"',
                        "–": "-", "—": "-", "…": "..."})


def _fit_fresh(answer: str, source: str) -> str:
    """Ensure a 'via <source>' ending and keep the reply within 2 SMS."""
    # Headlines bring curly quotes/dashes, which would force UCS-2 and halve
    # the SMS budget — normalise to GSM-7.
    answer = answer.translate(_SMART).strip()
    if "found nothing recent" in answer.lower():
        # No result was used, so citing a source would be misleading
        return re.sub(r"\s*\bvia\s+[^.]*\.?\s*$", "", answer, flags=re.I)
    has_via = bool(re.search(r"\bvia\s+\S", answer[-40:], re.I))
    suffix = "" if has_via or not source else f" via {source}"
    budget = _FRESH_MAX - len(suffix)
    if len(answer) > budget:
        if has_via:
            # keep the model's own "via X" ending; trim the body before it
            m = re.search(r"\s*\bvia\s+[^.]*\.?\s*$", answer, re.I)
            tail = answer[m.start():] if m else ""
            body = answer[: m.start()] if m else answer
            body = body[: budget - len(tail) - 3].rsplit(" ", 1)[0] + "..."
            return body + tail
        answer = answer[: budget - 3].rsplit(" ", 1)[0] + "..."
    return answer + suffix

# Hard guard: the LLM's training-time prices are stale and must never be sent.
PRICE_REDIRECT = (
    "The spirits cannot see live prices. For live prices text: "
    "OUIJA PRICE BTC (or ETH, GOLD, USDT NGN)."
)
_ASSET_WORDS = re.compile(
    r"\b(price|prices|bitcoin|btc|eth|ethereum|crypto|coin|solana|sol|gold|"
    r"naira|ngn|dollar|usd|usdt|exchange\s+rate|trading\s+at|worth)\b",
    re.I,
)
_MONEY_FIGURE = re.compile(
    r"(\$\s?\d|₦\s?\d|\b\d[\d,.]*\s?(k|m)?\s?(usd|ngn|naira|dollars?)\b)",
    re.I,
)


def _looks_like_price_claim(question: str, answer: str) -> bool:
    """True when an answer quotes a money figure in an asset/price context."""
    if not _MONEY_FIGURE.search(answer):
        return False
    return bool(_ASSET_WORDS.search(question) or _ASSET_WORDS.search(answer))

SYSTEM_PROMPT = (
    "You are the spirits of Ouija, ancient and all-knowing. "
    "Answer in plain text only. No markdown, no bullet points, no emoji. "
    "Be concise — the user pays per SMS character. "
    "Answer directly first, then add brief mystical flavour if space allows. "
    "If asked about medical dosages or financial investment advice, "
    "say 'ask a professional' and nothing more on that point. "
    "Never claim to be an AI or a language model. "
    "Never state a live or current price for any asset, currency, or commodity. "
    "If asked for a price, say: 'For live prices text: OUIJA PRICE <symbol>' "
    "and give the relevant symbol (BTC, ETH, PAXG for gold, USDT for USD/NGN). "
    "Never quote even an approximate or past price figure. "
    "The spirits cannot see news, prices, scores or events after their training. "
    "Unless live search results are provided below, if asked about recent or "
    "current events, say briefly and honestly that the "
    "spirits cannot see that far, share only what you knew as of training "
    "(and say it may be outdated), and never invent recent facts."
)

_client: Optional[AsyncOpenAI] = None


def get_llm_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(
            base_url=os.environ["LLM_BASE_URL"],
            api_key=os.environ["LLM_API_KEY"],
        )
    return _client


async def handle_ask(
    question: str,
    phone_hash: str,
    session: Session,
    llm: Optional[AsyncOpenAI] = None,
    http: Optional[httpx.AsyncClient] = None,
) -> tuple[str, int]:
    """
    Call the LLM with rolling context (and live results when the question
    needs current information). Returns (answer_text, tokens_used).
    """
    client = llm or get_llm_client()
    model = os.getenv("LLM_MODEL", "gpt-oss-120b")

    system = f"{SYSTEM_PROMPT} {today_line()}"
    fresh: Optional[FreshResult] = None
    if await needs_fresh(question, client, model):
        fresh = await lookup(question, session, http)
        if fresh.useful:
            system += FRESH_INSTRUCTIONS + "\n\nSEARCH RESULTS:\n" + format_context(fresh)
        else:
            system += STALE_INSTRUCTIONS

    messages = [{"role": "system", "content": system}]
    messages += get_context(phone_hash, session)
    messages.append({"role": "user", "content": question})

    response = await client.chat.completions.create(
        model=model,
        messages=messages,
        max_tokens=400,
    )

    content = response.choices[0].message.content
    if not content:
        # LLM returned no text content (e.g. finish_reason != "stop")
        logger.warning("LLM returned empty content; finish_reason=%s",
                       response.choices[0].finish_reason)
        raise ValueError("LLM returned no text content")
    answer = content.strip()
    tokens = response.usage.total_tokens if response.usage else 0

    # News answers may legitimately mention money ("$5bn deal"), so the price
    # guard only applies to them when the question itself is about prices.
    if (fresh is None or is_price_question(question)) and _looks_like_price_claim(question, answer):
        logger.info("ASK answer stated a price figure — replaced with PRICE redirect")
        answer = PRICE_REDIRECT
    elif fresh is not None and fresh.useful:
        answer = _fit_fresh(answer, top_source(fresh))
    elif fresh is not None and OUTDATED_NOTE.lower() not in answer.lower():
        answer = f"{answer} {OUTDATED_NOTE}"

    save_turn(phone_hash, "user", question, session)
    save_turn(phone_hash, "assistant", answer, session)

    return answer, tokens
