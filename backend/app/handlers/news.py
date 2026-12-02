"""NEWS handler — OUIJA NEWS <topic>: latest headlines summarised in ≤2 SMS.

Uses the news part of the fresh-info chain (Google News RSS → GDELT →
Tavily); Wikipedia is skipped because it is not a news source.
"""

import logging
import os
from typing import Optional

import httpx
from openai import AsyncOpenAI
from sqlmodel import Session

from app.fresh import format_context, lookup, today_line, top_source
from app.handlers.ask import FRESH_INSTRUCTIONS, _fit_fresh, get_llm_client

logger = logging.getLogger(__name__)

NEWS_SYSTEM = (
    "You are the spirits of Ouija relaying the latest news by SMS. Plain text "
    "only, no markdown, no emoji. Summarise the most important headline(s) "
    "about the topic."
)


def nothing_found(topic: str) -> str:
    return f"The spirits found nothing recent on {topic[:60]}."


async def handle_news(
    topic: str,
    session: Session,
    llm: Optional[AsyncOpenAI] = None,
    http: Optional[httpx.AsyncClient] = None,
) -> tuple[str, int]:
    result = await lookup(topic, session, http, news_only=True)
    if not result.useful:
        return nothing_found(topic), 0

    client = llm or get_llm_client()
    system = (
        f"{NEWS_SYSTEM} {today_line()}{FRESH_INSTRUCTIONS}"
        f"\n\nSEARCH RESULTS:\n{format_context(result)}"
    )
    resp = await client.chat.completions.create(
        model=os.getenv("LLM_MODEL", "gpt-oss-120b"),
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": f"Latest news on: {topic}"},
        ],
        max_tokens=400,
    )
    content = (resp.choices[0].message.content or "").strip()
    tokens = resp.usage.total_tokens if resp.usage else 0
    if not content:
        # Fall back to the top headline verbatim rather than failing
        it = result.items[0]
        content = f"{it.title}" + (f" ({it.date})" if it.date else "")
    return _fit_fresh(content, top_source(result)), tokens
