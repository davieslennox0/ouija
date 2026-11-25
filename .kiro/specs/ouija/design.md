# Ouija — Design

## Architecture overview

```
SMS (C71 user)
    │
    ▼ cellular
Nokia G21 (SMS Gateway for Android, cloud mode)
    │
    │ POST /webhook/sms  (sms:received event)
    │ X-Webhook-Token: <secret>
    ▼
Caddy (TLS termination, ouija.<domain>)
    │
    ▼ proxy localhost:8000
FastAPI backend  ─────────────────────────────────────────────┐
    │                                                          │
    ├─ webhook handler                                         │
    │     ├─ auth check (WEBHOOK_SECRET)                       │
    │     ├─ idempotency check (messageId in events table)     │
    │     ├─ rate limit check                                  │
    │     ├─ command parser                                     │
    │     ├─ handler (ask/price/remind/translate/help/forget)  │
    │     ├─ sms_guard.encode()                                │
    │     ├─ gateway.send() → api.sms-gate.app                │
    │     └─ SSE broadcast → /events                          │
    │                                                          │
    ├─ GET /events  (SSE)                                      │
    │                                                          │
    └─ static files  → frontend/dist/                          │
                                                               │
SQLite (ouija.db)                                             │
    ├─ events                                                  │
    ├─ memory                                                  │
    ├─ rate_limit                                              │
    └─ paging                                                  │
                                                               │
APScheduler (SQLAlchemyJobStore → ouija.db)                   │
    └─ REMIND jobs → gateway.send()                           │
                                                               │
React + Vite frontend (served as static)                       │
    └─ SSE consumer → Board animation + SidePanel             ◄┘
```

---

## Module design

### `sms_guard.py`

The single most critical module. Pure, no I/O, no imports beyond stdlib.

```python
GSM7_CHARS: frozenset[str]   # all 128 GSM-7 basic charset chars

def is_gsm7(text: str) -> bool: ...

def strip_non_sms(text: str) -> str:
    """Remove markdown, emoji, control chars. Keep GSM-7 and
    whitelisted Unicode if needed for translation output."""

def encode(text: str) -> list[str]:
    """
    1. strip_non_sms(text)
    2. detect encoding → gsm7 or ucs2
    3. single segment limit:
       - gsm7: 160; ucs2: 70
       - multi-segment limit: gsm7: 153; ucs2: 67
    4. split on word boundaries into ≤2 segments
    5. if truncated, replace last word(s) of seg 2 with "Reply MORE"
       ensuring the whole seg 2 still fits
    6. return list of 1 or 2 strings
    """
```

Word-boundary split algorithm:
- Tokenise on spaces.
- Greedily fill segment 1 up to limit chars.
- Greedily fill segment 2 up to (limit − len("Reply MORE") − 1) chars.
- Append "Reply MORE" if there was more text.

### `gateway.py`

```python
class SMSGateway:
    base_url: str   # SMS_GATEWAY_API
    auth: tuple     # (SMS_GATEWAY_USER, SMS_GATEWAY_PASS)

    async def send(self, to: str, text: str) -> None:
        """POST /messages with httpx.AsyncClient"""

    async def register_webhook(self, url: str) -> None:
        """POST /webhooks — called once at startup if not already registered"""
```

Uses `httpx.AsyncClient` with a 10-second timeout. Errors are caught, logged, and re-raised as `GatewayError` so the webhook handler can record them without crashing.

### `memory.py`

```python
def phone_hash(raw: str) -> str:
    """SHA-256(PHONE_SALT + E.164 number), hex digest"""

def get_context(phone_hash: str, session: Session) -> list[dict]:
    """Return last 6 turns as [{"role": ..., "content": ...}, ...]
    excluding rows older than 24h"""

def save_turn(phone_hash: str, role: str, content: str, session: Session) -> None:
    """Insert a memory row; prune to keep only last 6"""

def forget(phone_hash: str, session: Session) -> None:
    """Delete all memory rows for the number"""
```

### `rate_limit.py`

```python
def check_and_increment(phone_hash: str, session: Session) -> bool:
    """Returns True if the message is allowed.
    Uses a sliding window: counts rows in rate_limit
    with window_start > now - 60min. If count < 10, inserts and returns True.
    Otherwise returns False."""
```

SQLite's `datetime` comparisons are used. The table is pruned of old rows hourly by APScheduler.

### `events.py` (SSE)

```python
# In-process asyncio.Queue per connected client
_clients: list[asyncio.Queue]

async def broadcast(event: dict) -> None:
    for q in _clients:
        await q.put(event)

async def event_generator(request: Request) -> AsyncGenerator:
    q = asyncio.Queue()
    _clients.append(q)
    try:
        while True:
            if await request.is_disconnected():
                break
            event = await asyncio.wait_for(q.get(), timeout=15)
            yield f"data: {json.dumps(event)}\n\n"
    except asyncio.TimeoutError:
        yield ": keepalive\n\n"
    finally:
        _clients.remove(q)
```

SSE event shape:
```json
{
  "type": "inbound" | "outbound" | "error",
  "masked_number": "+234****1234",
  "command": "ASK",
  "text": "...",
  "latency_ms": 1234,
  "tokens": 87,
  "segments": 2,
  "timestamp": "ISO8601"
}
```

### `handlers/ask.py`

```python
SYSTEM_PROMPT = """
You are the spirits of Ouija. Answer in plain text only.
No markdown. No emoji. No bullet points.
Be direct, brief, mystical but accurate.
If asked about medical dosages or financial advice, say "ask a professional".
Answer concisely; every word costs the user money.
"""

async def handle_ask(question: str, phone_hash: str, session: Session) -> str:
    context = get_context(phone_hash, session)
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages += context
    messages.append({"role": "user", "content": question})
    # OpenAI-compatible call via LLM_BASE_URL / LLM_API_KEY / LLM_MODEL
    response = await llm_client.chat.completions.create(
        model=settings.LLM_MODEL,
        messages=messages,
        max_tokens=400,
    )
    answer = response.choices[0].message.content.strip()
    save_turn(phone_hash, "user", question, session)
    save_turn(phone_hash, "assistant", answer, session)
    return answer
```

The LLM client is instantiated once at startup from env vars and injected via FastAPI dependency.

### `handlers/price.py`

CoinGecko free API endpoint: `GET https://api.coingecko.com/api/v3/simple/price?ids={id}&vs_currencies={currency}`.

Symbol→ID resolution: first try the symbol as the id directly (many coins match), then fall back to searching `/coins/list` (cached in-process for 10 minutes).

```
PRICE BTC NGN  →  "BTC: 108,432,000 NGN"
PRICE ETH      →  "ETH: $3,241 USD"
```

### `handlers/remind.py`

Time parsing uses `dateparser` with `PREFER_DAY_OF_MONTH: "current"`, `TIMEZONE: "Africa/Lagos"`, `RETURN_AS_TIMEZONE_AWARE: True`.

```python
async def handle_remind(time_str: str, text: str, to: str, session: Session) -> str:
    dt = dateparser.parse(time_str, settings={...})
    if dt is None or dt < now():
        return "The spirits could not read that time. Try '6pm' or 'in 2 hours'."
    scheduler.add_job(
        send_reminder,
        trigger=DateTrigger(run_date=dt),
        args=[to, text],
        id=f"remind_{phone_hash(to)}_{dt.isoformat()}",
    )
    return f"Noted. The spirits will whisper at {dt.strftime('%d %b %H:%M')} Lagos time."
```

### `handlers/translate.py`

Supported langs: `yoruba`, `igbo`, `hausa`, `pidgin`. The command parser normalises the second word.

```python
LANG_NAMES = {"yoruba": "Yoruba", "igbo": "Igbo", "hausa": "Hausa", "pidgin": "Nigerian Pidgin"}

async def handle_translate(lang: str, text: str) -> str:
    if lang not in LANG_NAMES:
        return f"Unknown language. Try: yoruba, igbo, hausa, pidgin."
    prompt = f"Translate to {LANG_NAMES[lang]}. Reply with the translation only, no explanation."
    # LLM call with no memory context
```

Note: Yoruba output may contain diacritics (tone marks), which triggers UCS-2 encoding. The guard handles this correctly; the reply will be shorter but still within 2 segments.

---

## Command parser

```python
import re

COMMANDS = {
    "MORE": re.compile(r"^more\s*$", re.I),
    "PRICE": re.compile(r"^price\s+(\S+)(?:\s+(NGN|USD))?\s*$", re.I),
    "REMIND": re.compile(r"^remind\s+(.+?)\s{2,}(.+)$|^remind\s+(\S+(?:\s+\S+)?)\s+(.+)$", re.I),
    "TRANSLATE": re.compile(r"^translate\s+(yoruba|igbo|hausa|pidgin)\s+(.+)$", re.I),
    "HELP": re.compile(r"^help\s*$", re.I),
    "FORGET": re.compile(r"^forget\s*$", re.I),
    "ASK": re.compile(r"^ask\s+(.+)$", re.I),
}

def parse_command(text: str) -> tuple[str, dict]:
    """Returns (command_name, kwargs). Falls through to ASK."""
```

REMIND parsing is the most complex: `REMIND 6pm pick up kids` requires splitting the time from the reminder text. Heuristic: use `dateparser.search_dates` to find the longest parseable time substring at the start of the remainder, then treat everything after as the reminder text.

---

## Frontend design

### Component tree
```
App
 ├─ Board          ← Ouija board SVG, planchette
 │    └─ Planchette (CSS transition between letter positions)
 └─ SidePanel
      └─ EventRow[]
```

### SSE planchette animation

Each `outbound` SSE event carries the full `text` of one segment. The `Board` component plays a letter-by-letter animation: on each new segment text it queues characters, advancing the planchette to the matching board letter every 80ms. After the last character, the planchette idles on "GOODBYE".

### Board SVG
Classic Ouija layout: A–M top arc, N–Z bottom arc, 0–9 centre row, YES / NO corners, GOODBYE at bottom. Planchette is a CSS-transformed `<circle>` or `<ellipse>` that uses pre-computed `(x, y)` coordinates per character.

---

## Deployment layout

```
/srv/ouija/
  venv/           ← Python 3.12 venv
  backend/
  frontend/dist/  ← built by `npm run build`
  ouija.db
  .env
  ecosystem.config.js
  Caddyfile
```

pm2 ecosystem:
```js
module.exports = {
  apps: [{
    name: "ouija",
    cwd: "/srv/ouija/backend",
    interpreter: "/srv/ouija/venv/bin/python",
    script: "-m uvicorn app.main:app --host 127.0.0.1 --port 8000",
    env_file: "/srv/ouija/.env",
  }]
}
```

Caddyfile:
```
ouija.fadeapp.xyz {
  reverse_proxy localhost:8000
}
```

---

## Third-party API notes

### SMS Gateway for Android (cloud mode)
- Outbound: `POST https://api.sms-gate.app/3rdparty/v1/messages`
  - Basic Auth: gateway credentials from app's Home screen
  - Body: `{ "textMessage": { "text": "..." }, "phoneNumbers": ["..."] }`
- Inbound webhook: registered at startup via `POST https://api.sms-gate.app/3rdparty/v1/webhooks`
  - Body: `{ "url": "https://ouija.fadeapp.xyz/webhook/sms", "event": "sms:received" }`
  - Payload on trigger: `{ "deviceId": "...", "event": "sms:received", "id": "...", "webhookId": "...", "payload": { "messageId", "message", "sender", "recipient", "simNumber", "receivedAt" } }`
- HMAC-SHA256 signing: app sends `X-Signature` (hex) and `X-Timestamp` (Unix seconds). Signing key is set in app Settings → Webhooks → Signing Key and stored in `WEBHOOK_SECRET`. Verification: `HMAC-SHA256(key, raw_body + timestamp_str)`, constant-time compare, reject if `|now − timestamp| > 300s`.

### CoinGecko free API
- Base: `https://api.coingecko.com/api/v3`
- Price: `GET /simple/price?ids={coin_id}&vs_currencies=usd,ngn`
- Coin list (for symbol lookup): `GET /coins/list` — cache in-process, TTL 10 min
- No API key required for free tier; rate-limited to ~30 req/min

### Cerebras / OpenAI-compatible LLM
- Client: `openai.AsyncOpenAI(base_url=LLM_BASE_URL, api_key=LLM_API_KEY)`
- Model: `LLM_MODEL` env var
- Swappable: change `LLM_BASE_URL` + `LLM_API_KEY` + `LLM_MODEL` to use any OpenAI-compatible provider

---

## Key design decisions

| Decision | Choice | Reason |
|---|---|---|
| Webhook auth | Shared token header | SMS Gateway for Android supports custom headers on webhook delivery; simpler than HMAC on this integration |
| Phone privacy | SHA-256 + salt | Irreversible; fast; consistent lookup key |
| Memory store | SQLite rows | Fits in 1 GB RAM VPS; no extra process |
| Paging store | In-memory dict (phone_hash → pages) | Pages expire naturally; not worth persisting |
| SSE | In-process asyncio queues | No Redis/pubsub needed at this scale |
| Reminder jobs | APScheduler + SQLAlchemyJobStore | Survives restart; already a dependency |
| Frontend bundling | Served as FastAPI StaticFiles | One process, one port, no separate nginx needed |
| UCS-2 handling | Guard detects per-message | Correct per GSM 03.38; Yoruba translation triggers it automatically |
