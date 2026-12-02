"""Live-knowledge layer: freshness router + fresh-info source chain.

Router
    needs_fresh(question) — cheap keyword rules first; only ambiguous
    phrasings ("who is the president of…") fall back to a tiny LLM yes/no.
    Price questions never search (they belong to the PRICE handler).

Source chain (stop at first useful result; each source has a 6s timeout)
    a) Wikipedia API      — people/events (useful only if article is current)
    b) Google News RSS    — top 3 headlines (en-NG)
    c) GDELT DOC API      — news backup
    d) Tavily             — only if a–c found nothing; daily cap in SQLite
    e) nothing            — caller answers LLM-only with a "may be outdated" note

Cost guards
    identical lookups cached 15 min (in-memory)
    Tavily daily cap TAVILY_DAILY_CAP (default 30), counted per Lagos day in
    SQLite; cap reached or 429/432/433/credit errors → skip to (e).
"""

from __future__ import annotations

import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Optional
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import httpx
from sqlmodel import Session

logger = logging.getLogger(__name__)

LAGOS = ZoneInfo("Africa/Lagos")
SOURCE_TIMEOUT = 6.0
CACHE_TTL = 900.0  # 15 minutes

# Wikimedia's robot policy rejects (403) UAs without a contact URL.
UA = "OuijaSMS/1.0 (https://ouija.fadeapp.xyz)"


def now_lagos() -> datetime:
    return datetime.now(LAGOS)


def today_line() -> str:
    """Human date line injected into every LLM system prompt."""
    return f"Today's date is {now_lagos():%A, %d %B %Y} (Africa/Lagos)."


# ---------------------------------------------------------------------------
# Freshness router
# ---------------------------------------------------------------------------

_STRONG = re.compile(
    r"\b(news|latest|today|tonight|yesterday|this\s+(?:week|month|year|morning|weekend)"
    r"|last\s+(?:night|week|weekend)|recent|recently|current|currently|right\s+now"
    r"|nowadays|breaking|update\s+on|updates?|who\s+won|won\s+the|winner\s+of|died|dies"
    r"|dead|death\s+of|passed\s+away|killed|arrested|resign(?:ed|s)?|elected|election|elections"
    r"|score|scores|scored|fixture|fixtures|results?\s+of|what\s+happened|happening"
    r"|trending|20(?:2[4-9]|3\d))\b",
    re.I,
)

# Present-tense questions about office-holders / named people: ambiguous.
_AMBIGUOUS = re.compile(
    r"\b(who\s+is\s+the|who\s+is|who's|is\s+\w+\s+still|still\s+alive|president\s+of"
    r"|governor\s+of|prime\s+minister|minister\s+of|ceo\s+of|coach\s+of|captain\s+of"
    r"|champion|leading|leads?\s+the|status\s+of)\b",
    re.I,
)

# Price/market questions are owned by the PRICE handler — never search them.
_PRICE_Q = re.compile(
    r"\b(price|prices|rate|rates|exchange|worth|cost|trading\s+at|how\s+much)\b.*"
    r"\b(bitcoin|btc|eth|ethereum|crypto|coin|sol|solana|gold|naira|ngn|dollar|usd|usdt)\b"
    r"|\b(bitcoin|btc|eth|ethereum|crypto|gold|naira|dollar|usd|usdt)\b.*"
    r"\b(price|prices|rate|rates|worth|cost|trading\s+at)\b",
    re.I,
)


def is_price_question(q: str) -> bool:
    return bool(_PRICE_Q.search(q))


async def needs_fresh(question: str, llm=None, model: Optional[str] = None) -> bool:
    """Decide whether a question needs current information."""
    if is_price_question(question):
        return False
    if _STRONG.search(question):
        return True
    if not _AMBIGUOUS.search(question) or llm is None:
        return False
    # Ambiguous: tiny yes/no classification (short timeout; failure → False)
    try:
        import asyncio
        resp = await asyncio.wait_for(
            llm.chat.completions.create(
                model=model or os.getenv("LLM_MODEL", "gpt-oss-120b"),
                messages=[
                    {"role": "system", "content": (
                        "Reply with exactly one word: yes or no. Does answering this "
                        "question correctly require information that may have changed "
                        "in the last two years (current office-holders, recent events, "
                        "whether someone is alive, latest results)?")},
                    {"role": "user", "content": question[:300]},
                ],
                max_tokens=3,
            ),
            timeout=4.0,
        )
        word = (resp.choices[0].message.content or "").strip().lower()
        return word.startswith("y")
    except Exception as exc:
        logger.info("fresh classifier failed (%s) — treating as not fresh", exc)
        return False


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

@dataclass
class Item:
    title: str
    snippet: str = ""
    date: str = ""
    source: str = ""          # publisher shown to the user, e.g. "BBC"


@dataclass
class FreshResult:
    source: str               # which chain step answered: wikipedia/gnews/gdelt/tavily/none
    items: list[Item] = field(default_factory=list)
    tavily_blocked: bool = False   # cap reached or credit/rate error

    @property
    def useful(self) -> bool:
        return bool(self.items)


_cache: dict[str, tuple[float, FreshResult]] = {}


def _norm(q: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", q.lower())).strip()


_FILLER = re.compile(
    r"\b(what|whats|what's|who|whos|who's|is|are|was|were|the|a|an|of|in|on|at|to|for"
    r"|about|did|does|do|has|have|had|tell|me|please|latest|news|today|now|current"
    r"|currently|recent|recently|happened|happening|any|update|updates|spirits|ouija)\b",
    re.I,
)


def search_query(question: str) -> str:
    """Strip filler words so news/wiki searches hit the main entity."""
    q = _FILLER.sub(" ", _norm(question))
    q = re.sub(r"\s+", " ", q).strip()
    return q or _norm(question)


def _domain_label(url: str) -> str:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    known = {
        "bbc.com": "BBC", "bbc.co.uk": "BBC", "reuters.com": "Reuters",
        "aljazeera.com": "Al Jazeera", "cnn.com": "CNN", "punchng.com": "Punch",
        "premiumtimesng.com": "Premium Times", "vanguardngr.com": "Vanguard",
        "channelstv.com": "Channels TV", "thecable.ng": "TheCable",
        "apnews.com": "AP", "theguardian.com": "The Guardian",
        "guardian.ng": "Guardian Nigeria", "en.wikipedia.org": "Wikipedia",
    }
    return known.get(host, host.split(":")[0])


# ---------------------------------------------------------------------------
# (a) Wikipedia
# ---------------------------------------------------------------------------

_RECENT_HEAD = re.compile(
    r"^==+\s*([^=]*(recent|later|current|20(?:2[3-9]|3\d))[^=]*)==+\s*$", re.I | re.M,
)


async def from_wikipedia(q: str, http: httpx.AsyncClient) -> list[Item]:
    api = "https://en.wikipedia.org/w/api.php"
    r = await http.get(api, params={
        "action": "query", "list": "search", "srsearch": q,
        "srlimit": 1, "format": "json",
    })
    r.raise_for_status()
    hits = r.json().get("query", {}).get("search", [])
    if not hits:
        return []
    title = hits[0]["title"]
    r = await http.get(api, params={
        "action": "query", "prop": "extracts|info", "explaintext": 1,
        "exsectionformat": "wiki", "titles": title, "format": "json",
        "redirects": 1,
    })
    r.raise_for_status()
    pages = r.json().get("query", {}).get("pages", {})
    page = next(iter(pages.values()), {})
    text = page.get("extract", "") or ""
    if not text:
        return []
    intro = text.split("\n==", 1)[0].strip()
    recent = ""
    m = _RECENT_HEAD.search(text)
    if m:
        body = text[m.end():]
        nxt = re.search(r"^==", body, re.M)
        recent = body[: nxt.start() if nxt else len(body)].strip()

    # "Useful" only if the article reflects the present: it mentions this or
    # last year, or has a recent-events style section. Otherwise a stale
    # article would be presented as current.
    yr = now_lagos().year
    if not recent and not re.search(rf"\b({yr}|{yr - 1})\b", text):
        return []

    items = [Item(title=title, snippet=intro[:600],
                  date=(page.get("touched", "") or "")[:10], source="Wikipedia")]
    if recent:
        items.append(Item(title=f"{title} — {m.group(1).strip()}",
                          snippet=recent[-800:], source="Wikipedia"))
    return items


# ---------------------------------------------------------------------------
# (b) Google News RSS
# ---------------------------------------------------------------------------

async def from_google_news(q: str, http: httpx.AsyncClient) -> list[Item]:
    r = await http.get("https://news.google.com/rss/search", params={
        "q": q, "hl": "en-NG", "gl": "NG", "ceid": "NG:en",
    })
    r.raise_for_status()
    root = ET.fromstring(r.content)
    items: list[Item] = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src_el = it.find("source")
        src = (src_el.text or "").strip() if src_el is not None else ""
        if src and title.endswith(f" - {src}"):
            title = title[: -len(f" - {src}")]
        date = ""
        pub = it.findtext("pubDate")
        if pub:
            try:
                date = parsedate_to_datetime(pub).astimezone(LAGOS).strftime("%d %b %Y")
            except Exception:
                date = pub
        if title:
            items.append(Item(title=title, date=date, source=src or "Google News"))
        if len(items) >= 3:
            break
    return items


# ---------------------------------------------------------------------------
# (c) GDELT
# ---------------------------------------------------------------------------

async def from_gdelt(q: str, http: httpx.AsyncClient) -> list[Item]:
    r = await http.get("https://api.gdeltproject.org/api/v2/doc/doc", params={
        "query": q, "mode": "artlist", "maxrecords": 3, "format": "json",
        "sort": "datedesc", "sourcelang": "english", "timespan": "1month",
    })
    r.raise_for_status()
    try:
        arts = r.json().get("articles", [])
    except ValueError:  # GDELT returns plain-text errors for bad queries
        return []
    items = []
    for a in arts[:3]:
        d = a.get("seendate", "")
        date = f"{d[6:8]}/{d[4:6]}/{d[0:4]}" if len(d) >= 8 else ""
        items.append(Item(title=a.get("title", "").strip(), date=date,
                          source=_domain_label(a.get("url", "")) or a.get("domain", "")))
    return [i for i in items if i.title]


# ---------------------------------------------------------------------------
# (d) Tavily — capped
# ---------------------------------------------------------------------------

class TavilyBlocked(Exception):
    """Cap reached or credit/rate-limit error: skip straight to LLM-only."""


def _cap() -> int:
    try:
        return int(os.getenv("TAVILY_DAILY_CAP", "30"))
    except ValueError:
        return 30


def tavily_used_today(session: Session) -> int:
    from app.models import TavilyUsage
    row = session.get(TavilyUsage, now_lagos().date().isoformat())
    return row.count if row else 0


def _tavily_increment(session: Session) -> None:
    from app.models import TavilyUsage
    day = now_lagos().date().isoformat()
    row = session.get(TavilyUsage, day)
    if row:
        row.count += 1
    else:
        row = TavilyUsage(day=day, count=1)
    session.add(row)
    session.commit()


async def from_tavily(q: str, http: httpx.AsyncClient, session: Session) -> list[Item]:
    key = os.getenv("TAVILY_API_KEY", "").strip()
    if not key:
        return []
    if tavily_used_today(session) >= _cap():
        raise TavilyBlocked("daily cap reached")
    _tavily_increment(session)   # count attempts, so failures can't loop past the cap
    r = await http.post(
        "https://api.tavily.com/search",
        headers={"Authorization": f"Bearer {key}"},
        json={"query": q, "search_depth": "basic", "max_results": 3},
    )
    if r.status_code in (429, 432, 433) or (
        r.status_code in (401, 402, 403) and "credit" in r.text.lower()
    ):
        raise TavilyBlocked(f"Tavily {r.status_code}")
    r.raise_for_status()
    out = []
    for res in r.json().get("results", [])[:3]:
        out.append(Item(
            title=(res.get("title") or "").strip(),
            snippet=(res.get("content") or "").strip()[:400],
            date=(res.get("published_date") or "")[:16],
            source=_domain_label(res.get("url", "")),
        ))
    return [i for i in out if i.title]


# ---------------------------------------------------------------------------
# Chain
# ---------------------------------------------------------------------------

_http: Optional[httpx.AsyncClient] = None


def _get_http() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(
            timeout=SOURCE_TIMEOUT, headers={"User-Agent": UA}, follow_redirects=True,
        )
    return _http


async def lookup(
    question: str,
    session: Session,
    http: Optional[httpx.AsyncClient] = None,
    news_only: bool = False,
) -> FreshResult:
    """Run the source chain; returns the first useful result or source='none'."""
    q = search_query(question)
    ck = f"{'n' if news_only else 'a'}:{q}"
    hit = _cache.get(ck)
    if hit and time.monotonic() - hit[0] < CACHE_TTL:
        logger.info("fresh: source=%s (cached)", hit[1].source)
        return hit[1]

    client = http or _get_http()
    steps = [("gnews", from_google_news), ("gdelt", from_gdelt)]
    if not news_only:
        steps.insert(0, ("wikipedia", from_wikipedia))

    result = FreshResult(source="none")
    for name, fn in steps:
        try:
            items = await fn(q, client)
        except Exception as exc:
            logger.info("fresh: %s failed: %s", name, type(exc).__name__)
            continue
        if items:
            result = FreshResult(source=name, items=items)
            break
    else:
        try:
            items = await from_tavily(q, client, session)
            if items:
                result = FreshResult(source="tavily", items=items)
        except TavilyBlocked as exc:
            logger.info("fresh: tavily blocked: %s", exc)
            result = FreshResult(source="none", tavily_blocked=True)
        except Exception as exc:
            logger.info("fresh: tavily failed: %s", type(exc).__name__)

    logger.info("fresh: source=%s items=%d", result.source, len(result.items))
    _cache[ck] = (time.monotonic(), result)
    return result


def format_context(result: FreshResult) -> str:
    lines = []
    for i, it in enumerate(result.items, 1):
        bits = [f"{i}. {it.title}"]
        if it.date:
            bits.append(f"({it.date})")
        if it.source:
            bits.append(f"[source: {it.source}]")
        lines.append(" ".join(bits))
        if it.snippet:
            lines.append(f"   {it.snippet}")
    return "\n".join(lines)


def top_source(result: FreshResult) -> str:
    return result.items[0].source if result.items else ""
