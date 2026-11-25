# Ouija — Requirements

## Overview
Ouija is an SMS-based AI oracle. Any phone texts a number; "the spirits" answer by SMS. The backend runs on a Vultr VPS, uses a Nokia G21 running SMS Gateway for Android (cloud mode) as the physical gateway, and an LLM (Cerebras) for answers.

---

## 1. Inbound SMS webhook

### REQ-1.1 Webhook endpoint
The backend MUST expose `POST /webhook/sms` that accepts the SMS Gateway for Android `sms:received` event payload:
```json
{
  "deviceId": "ffffffffceb0b1db0000018e937c815b",
  "event": "sms:received",
  "id": "Ey6ECgOkVVFjz3CL48B8C",
  "webhookId": "LreFUt-Z3sSq0JufY9uWB",
  "payload": {
    "messageId": "abc123",
    "message": "What is life?",
    "sender": "+2348012345678",
    "recipient": "+2348087654321",
    "simNumber": 1,
    "receivedAt": "2024-06-07T11:41:31.000+07:00"
  }
}
```
The phone number is in `payload.sender` (not `payload.phoneNumber` — corrected from initial design).

### REQ-1.2 Webhook authentication
The endpoint MUST verify the HMAC-SHA256 signature that SMS Gateway for Android attaches to every delivery:
- `X-Signature`: hex HMAC-SHA256 of `(raw_body + X-Timestamp)`
- `X-Timestamp`: Unix timestamp (seconds, UTC)

Verification steps:
1. Read raw request bytes **before** JSON parsing.
2. Reject if `|now − X-Timestamp| > 300` seconds (replay guard).
3. Compute `HMAC-SHA256(key=WEBHOOK_SECRET, msg=(raw_body + timestamp_str))`.
4. Compare with `X-Signature` using `hmac.compare_digest` (constant-time).
5. Return HTTP 401 on any failure.

The signing key is configured once in the SMS Gateway app under Settings → Webhooks → Signing Key and stored in env var `WEBHOOK_SECRET`.

### REQ-1.3 Idempotency
If `messageId` has already been processed, the webhook handler MUST return 200 without re-processing.

---

## 2. Command parsing

The body of the inbound SMS is stripped of leading/trailing whitespace and matched case-insensitively against the following commands. If no command prefix matches, the message is treated as `ASK`.

| Command | Pattern | Description |
|---|---|---|
| ASK | `ASK <text>` or any unrecognised text | LLM free-text answer |
| MORE | `MORE` | Next page of the last long answer |
| PRICE | `PRICE <SYMBOL> [NGN\|USD]` | Crypto/fiat price from CoinGecko |
| REMIND | `REMIND <time> <text>` | Schedule an outbound SMS |
| TRANSLATE | `TRANSLATE <lang> <text>` | Translate to Yoruba/Igbo/Hausa/Pidgin |
| HELP | `HELP` | One-SMS command list |
| FORGET | `FORGET` | Wipe this number's memory |

---

## 3. SMS voice and length guard

### REQ-3.1 Plain text
All outbound SMS text MUST contain only GSM-7 characters unless the content inherently requires non-GSM characters (e.g. Yoruba tone marks). No markdown, no emoji, no bullet symbols.

### REQ-3.2 Encoding detection
The guard MUST detect whether a string requires GSM-7 (160 chars/segment, 153 when concatenated) or UCS-2 (70 chars/segment, 67 when concatenated).

### REQ-3.3 Two-segment max
The guard MUST split output to at most 2 segments. If the full text exceeds 2 segments, it truncates at a word boundary and appends "Reply MORE" to the last segment.

### REQ-3.4 Paging
The full response text is stored in memory per-phone-number. `MORE` retrieves the next page (segments 3–4 of the original response), again capped at 2 segments.

### REQ-3.5 Pure-function contract
`encode(text: str) -> list[str]` is a pure function with no side effects. It is independently testable.

### REQ-3.6 Property tests
Hypothesis must verify:
- For any input string, `encode` returns 1 or 2 segments.
- Each segment is within the byte limit for its encoding.
- No markdown (`*`, `_`, `#`, `` ` ``) or emoji survives in the output.
- Paging reconstructs the full content across all pages.

---

## 4. Handlers

### REQ-4.1 ASK
Calls the LLM with the user's question and the last 6 turns of memory. System prompt enforces the sms-voice rules. Response is encoded by the guard and stored for paging.

### REQ-4.2 PRICE
Calls CoinGecko free API (`/simple/price`). Supports any coin ID or symbol. Default currency is USD; NGN is supported via the `vs_currencies` parameter. Returns `BTC: $67,432 USD` style text. Handles unknown symbols gracefully.

### REQ-4.3 REMIND
Parses natural-language time expressions in Africa/Lagos timezone:
- `6pm` → today at 18:00 Lagos
- `tomorrow 8am` → next day 08:00 Lagos
- `in 2 hours` → now + 2 h Lagos
Schedules an APScheduler job that sends the reminder text to the same phone number at the target time. Stores the job in SQLite (survives restart via `SQLAlchemyJobStore`).

### REQ-4.4 TRANSLATE
Calls the LLM with a translation prompt. Supported target languages: Yoruba, Igbo, Hausa, Nigerian Pidgin. Invalid language name returns a helpful SMS error.

### REQ-4.5 HELP
Returns a fixed one-SMS string listing all commands. Hardcoded, no LLM call.

### REQ-4.6 FORGET
Deletes all memory rows for the hashed phone number. Confirms with a short SMS.

---

## 5. Memory

### REQ-5.1 Rolling context
Each unique phone number has a rolling window of the last 6 message/response turns stored in SQLite.

### REQ-5.2 Expiry
Memory rows older than 24 hours are excluded from LLM context and are deleted by a background cleanup job that runs every hour.

### REQ-5.3 Privacy
Phone numbers are never stored in plaintext. They are stored as `SHA-256(salt + E.164_number)` where `salt` is a random value set at deploy time via env var `PHONE_SALT`.

---

## 6. Rate limiting

### REQ-6.1 Per-number limit
Maximum 10 inbound messages per phone number per rolling 60-minute window, tracked in SQLite.

### REQ-6.2 Exceeded response
When the limit is exceeded, the server MUST send one friendly SMS ("The spirits need rest. Try again soon.") and return HTTP 200 to the gateway (do not return 429, which would cause retry loops).

---

## 7. Outbound SMS

### REQ-7.1 Gateway API
Outbound messages are sent via `POST https://api.sms-gate.app/3rdparty/v1/messages` with HTTP Basic Auth (`SMS_GATEWAY_USER`, `SMS_GATEWAY_PASS`).

### REQ-7.2 Payload
```json
{
  "textMessage": { "text": "<segment text>" },
  "phoneNumbers": ["<E.164 number>"]
}
```
Each segment of a multi-segment reply is sent as a separate API call in order.

### REQ-7.3 Error handling
If the gateway returns non-2xx, the error is logged and the SSE feed shows a failure event. The webhook still returns 200 to prevent duplicate delivery.

---

## 8. Séance room (web UI)

### REQ-8.1 Stack
React + Vite + TypeScript, served as static files by FastAPI from `/` at the same origin.

### REQ-8.2 SSE feed
`GET /events` streams Server-Sent Events. Each inbound message and each outbound segment fires an event. The UI consumes the stream.

### REQ-8.3 Visual design
Dark "candle-lit" Ouija board theme. The board area shows the planchette spelling out the reply letter-by-letter via CSS animation as characters arrive.

### REQ-8.4 Side panel
Live table of recent events showing: masked number (e.g. `+234****1234`), command type, latency (ms from inbound to first segment sent), LLM tokens used, number of segments sent.

### REQ-8.5 Masking
The UI never shows a full phone number. Numbers are masked as `<country-code>****<last4>`.

---

## 9. Data model (SQLite via SQLModel)

| Table | Columns |
|---|---|
| `events` | id, phone_hash, raw_command, command_type, response_preview, latency_ms, tokens_used, segments_sent, created_at |
| `memory` | id, phone_hash, role (user/assistant), content, created_at |
| `rate_limit` | id, phone_hash, window_start, count |
| `paging` | id, phone_hash, pages (JSON array of segment strings), page_index, created_at |

---

## 10. Security

### REQ-10.1 Webhook secret
See REQ-1.2.

### REQ-10.2 No phone plaintext
See REQ-5.3.

### REQ-10.3 Input sanitisation
LLM prompts are constructed with user input interpolated safely (not via string concatenation into instruction position). System prompt is never overridable by user input.

### REQ-10.4 Medical/financial guardrail
The system prompt instructs the LLM to never give medical dosages or financial advice and to redirect to "ask a professional."

---

## 11. Configuration (all via `.env`)

| Variable | Purpose | Default |
|---|---|---|
| `LLM_BASE_URL` | OpenAI-compatible base URL | `https://api.cerebras.ai/v1` |
| `LLM_API_KEY` | LLM API key | — |
| `LLM_MODEL` | Model name | `gpt-oss-120b` |
| `SMS_GATEWAY_USER` | SMS gateway Basic Auth username | — |
| `SMS_GATEWAY_PASS` | SMS gateway Basic Auth password | — |
| `SMS_GATEWAY_API` | Base URL for gateway API | `https://api.sms-gate.app/3rdparty/v1` |
| `WEBHOOK_SECRET` | Shared secret for inbound webhook auth | — |
| `PHONE_SALT` | Salt for phone number hashing | — |
| `DATABASE_URL` | SQLite path | `sqlite:///./ouija.db` |
| `TIMEZONE` | Default timezone for reminders | `Africa/Lagos` |
| `PORT` | Server port | `8000` |

---

## 12. Deployment

### REQ-12.1 Process manager
The backend is managed by pm2 (`pm2 start ecosystem.config.js`). The frontend is built to `frontend/dist/` and served as static files.

### REQ-12.2 Reverse proxy
Caddy proxies `ouija.<domain>` → `localhost:8000`. TLS is automatic. Config is a Caddyfile.

### REQ-12.3 No Docker
Deployment installs Python deps into a venv, Node deps locally. No container runtime required.

---

## 13. Project structure

```
ouija/
  backend/
    app/
      main.py          # FastAPI app, lifespan, SSE
      models.py        # SQLModel tables
      sms_guard.py     # Pure encode() function
      handlers/
        ask.py
        price.py
        remind.py
        translate.py
        help.py
        forget.py
      gateway.py       # Outbound SMS client
      memory.py        # Rolling context helpers
      rate_limit.py    # Rate limit helpers
      scheduler.py     # APScheduler setup
      events.py        # SSE broadcast
    tests/
      test_sms_guard.py     # Hypothesis property tests
      test_handlers.py
  frontend/
    src/
      App.tsx
      Board.tsx        # Ouija board + planchette animation
      SidePanel.tsx
      useSSE.ts
    index.html
    vite.config.ts
  .env.example
  ecosystem.config.js  # pm2
  Caddyfile
  .kiro/
    steering/
    hooks/
    specs/
  LICENSE
  README.md
  KIRO.md
  DEMO.md
```

---

## 14. Deliverables checklist

- [ ] Apache-2.0 `LICENSE`
- [ ] `README.md` with problem statement, Mermaid architecture diagram, run instructions, G21 setup guide
- [ ] `KIRO.md` write-up of how specs/steering/hooks/property tests were used
- [ ] `DEMO.md` 3-minute demo script
- [ ] `.kiro/hooks/` — pytest on backend `.py` save; property tests on `sms-voice.md` save
- [ ] `.env.example` with all variables
- [ ] `Caddyfile` for `ouija.<domain>`
- [ ] `ecosystem.config.js` for pm2
