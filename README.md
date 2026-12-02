# Ouija — AI over plain SMS

Any phone texts a number; "the spirits" answer by SMS. No internet required on the user's end. Works on a Nokia feature phone with 2G signal.

Built for Kiroween 2026, Resurrection category.

**Live séance room:** https://ouija.fadeapp.xyz — watch questions arrive and the planchette spell each answer in real time.

## How to text it

Every message must start with the summon word **OUIJA**. Texts without it are ignored completely: never processed, stored or shown on the live board (privacy filter).

```
OUIJA who won the AFCON final?
OUIJA NEWS super eagles
OUIJA PRICE BTC NGN
OUIJA how much is gold
OUIJA REMIND 6pm call mama
OUIJA TRANSLATE yoruba good morning
OUIJA HELP
```

Send these to the Ouija gateway number shown in the demo. Each reply arrives as one SMS of at most 2 segments; long answers end with "Reply MORE".

---

## The problem

Hundreds of millions of people own feature phones or ration mobile data. They can text, but they can't browse. Ouija gives them access to an AI oracle over plain SMS — ask any question (including current events, via live search), get crypto/gold/naira prices, set reminders, translate to Yoruba/Igbo/Hausa/Pidgin — no data plan, no smartphone.

---

## Architecture

```mermaid
flowchart TD
    C71[POCO C71\nuser phone] -->|SMS| G21[Nokia G21\nSMS Gateway for Android]
    G21 -->|POST /webhook/sms\nHMAC-SHA256| Caddy[Caddy\nTLS termination]
    Caddy -->|proxy| API[FastAPI backend\nlocalhost:8000]
    API -->|HMAC verify| Auth{Auth OK?}
    Auth -->|No| Reject[HTTP 401]
    Auth -->|Yes| Gate[summon word OUIJA\n→ messageId seen-set]
    Gate --> Pipeline[rate limit → parse → handler]
    Pipeline -->|LLM| Cerebras[Cerebras API\nOpenAI-compatible]
    Pipeline -->|prices, 60s cache| CoinGecko[CoinGecko free API]
    Pipeline -->|fresh questions| Chain[Wikipedia → Google News RSS\n→ GDELT → Tavily, 15 min cache]
    Pipeline -->|schedule| APScheduler[APScheduler\nSQLite job store]
    Pipeline -->|reply| Gateway[api.sms-gate.app]
    Gateway -->|SMS| G21
    G21 -->|SMS| C71
    API -->|SSE| Browser[Séance room\nReact + Vite]
    API --- DB[(SQLite\nouija.db)]
```

### Request flow

1. **Gateway → webhook.** SMS Gateway for Android POSTs `sms:received` to `/webhook/sms`, signed with HMAC-SHA256. On startup the backend lists registered webhooks and creates one only if none exists, deleting any duplicates. Duplicate webhooks were the cause of doubled replies.
2. **Filters.** Loop guard (ignore our own numbers), summon word `OUIJA`, then an **idempotency seen-set** in SQLite: each `messageId` is claimed before processing, so retries or duplicate deliveries never produce a second reply.
3. **Parse.** Explicit commands, plus natural-language price questions ("price of bitcoin", "dollar to naira", "gold price") routed to PRICE. The LLM never states prices; an output guard replaces any price figure with a pointer to `OUIJA PRICE`.
4. **Live knowledge.** Every prompt carries today's date (Africa/Lagos). A freshness router (keyword rules, tiny LLM yes/no for ambiguous cases) sends current-events questions through a source chain: Wikipedia → Google News RSS → GDELT → Tavily (daily cap `TAVILY_DAILY_CAP`, tracked in SQLite). Each source has a 6s timeout. The LLM answers only from the results and ends with "via <source>". If nothing is found, it answers from training with a "may be outdated" note.
5. **Encode & send.** `sms_guard` strips markdown/emoji, picks GSM-7 or UCS-2 and fits the reply in ≤2 segments, sent as **one** gateway message. Overflow is stored for `MORE`, starting exactly where the reply stopped.
6. **Séance room.** Each exchange is broadcast over SSE (through Caddy) to the React board: the question fades in as ghostly text, then the planchette spells the answer.

---

## Commands (case-insensitive, after `OUIJA`)

| Command | Example | Description |
|---|---|---|
| `ASK` or free text | `What is consciousness?` | LLM answer |
| `MORE` | `MORE` | Next page of a long answer |
| `PRICE` | `PRICE BTC NGN`, `price of gold`, `dollar to naira` | Live price (CoinGecko) in USD or NGN |
| `NEWS` | `NEWS super eagles` | Latest headlines on a topic, with source |
| `REMIND` | `REMIND 6pm pick up kids` | Schedule an SMS reminder |
| `TRANSLATE` | `TRANSLATE yoruba Good morning` | Translate (Yoruba/Igbo/Hausa/Pidgin) |
| `HELP` | `HELP` | List all commands |
| `FORGET` | `FORGET` | Wipe conversation memory |

---

## Running locally

### Prerequisites
- Python 3.12+
- Node.js 18+

### Backend

```bash
git clone https://github.com/your-org/ouija
cd ouija
python3 -m venv venv
source venv/bin/activate
pip install -r backend/requirements.txt

cp .env.example .env
# edit .env — fill in LLM_API_KEY, SMS_GATEWAY_USER, etc.

cd backend
uvicorn app.main:app --reload --port 8000
```

### Frontend (dev)

```bash
cd frontend
npm install
npm run dev
# opens http://localhost:5173 with proxy to backend
```

### Tests

```bash
cd backend
timeout 300 pytest -q        # all tests (227)
pytest tests/test_sms_guard.py -v   # Hypothesis property tests (~60s)
```

---

## Deploying to the VPS

```bash
# On the VPS (as root or deploy user)
git clone https://github.com/your-org/ouija /srv/ouija
cd /srv/ouija

python3.12 -m venv venv
source venv/bin/activate
pip install -r backend/requirements.txt

cd frontend
npm install
npm run build        # produces frontend/dist/

cd /srv/ouija
cp .env.example .env
# edit .env with real credentials

# Install pm2 globally if needed
npm install -g pm2
pm2 start ecosystem.config.js
pm2 save

# Install Caddy and place Caddyfile
caddy run --config /srv/ouija/Caddyfile
```

---

## Nokia G21 gateway setup

The Nokia G21 runs [SMS Gateway for Android](https://sms-gate.app) in cloud mode.

1. Install the app from [GitHub releases](https://github.com/capcom6/android-sms-gateway/releases).
2. Open the app → tap **Start Service**. On first run it auto-registers — no email needed.
3. Note the **Username** and **Password** shown on the Home tab. Put them in `.env` as `SMS_GATEWAY_USER` and `SMS_GATEWAY_PASS`.
4. Go to **Settings → Webhooks → Signing Key** and set a random secret. Put the same value in `.env` as `WEBHOOK_SECRET`.
5. The backend registers the inbound webhook automatically on startup (once; duplicates are removed) at `https://ouija.fadeapp.xyz/webhook/sms`. You can verify under **Settings → Webhooks → Registered webhooks** in the app.
6. Ensure the G21 has a SIM inserted, SMS permissions granted, and stays connected to WiFi or mobile data.

---

## License

Apache-2.0 — see [LICENSE](LICENSE).
