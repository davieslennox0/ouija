"""ASK handler — LLM free-text answer with rolling memory context."""

import os
import logging
import re
from typing import Optional

from openai import AsyncOpenAI
from sqlmodel import Session

from app.memory import get_context, save_turn

logger = logging.getLogger(__name__)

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
    "If asked about recent or current events, say briefly and honestly that the "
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
) -> tuple[str, int]:
    """
    Call the LLM with rolling context.
    Returns (answer_text, tokens_used).
    """
    client = llm or get_llm_client()
    model = os.getenv("LLM_MODEL", "gpt-oss-120b")

    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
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

    if _looks_like_price_claim(question, answer):
        logger.info("ASK answer stated a price figure — replaced with PRICE redirect")
        answer = PRICE_REDIRECT

    save_turn(phone_hash, "user", question, session)
    save_turn(phone_hash, "assistant", answer, session)

    return answer, tokens
