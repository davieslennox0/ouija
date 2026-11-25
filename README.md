# Ouija — AI over plain SMS

Any phone texts a number; "the spirits" answer by SMS. No internet required on the user's end. Works on a Nokia feature phone with 2G signal.

Built for Kiroween 2026, Resurrection category.

---

## The problem

Hundreds of millions of people own feature phones or ration mobile data. They can text, but they can't browse. Ouija gives them access to an AI oracle over plain SMS — ask any question, get crypto prices, set reminders, translate to Yoruba/Igbo/Hausa/Pidgin — no data plan, no smartphone.

---

## Architecture

```mermaid
flowchart TD
    C71[POCO C71\nuser phone] -->|SMS| G21[Nokia G21\nSMS Gateway for Android]
    G21 -->|POST /webhook/sms\nHMAC-SHA256| Caddy[Caddy\nTLS termination]
    Caddy -->|proxy| API[FastAPI backend\nlocalhost:8000]
    API -->|HMAC verify| Auth{Auth OK?}
    Auth -->|No| Reject[HTTP 401]
    Auth -->|Yes| Pipeline[rate limit → parse → handler]
    Pipeline -->|LLM| Cerebras[Cerebras API\nOpenAI-compatible]
    Pipeline -->|prices| CoinGecko[CoinGecko free API]
    Pipeline -->|schedule| APScheduler[APScheduler\nSQLite job store]
    Pipeline -->|reply| Gateway[api.sms-gate.app]
    Gateway -->|SMS| G21
    G21 -->|SMS| C71
    API -->|SSE| Browser[Séance room\nReact + Vite]
    API --- DB[(SQLite\nouija.db)]
```

---

## Commands (case-insensitive)

| Command | Example | Description |
|---|---|---|
| `ASK` or free text | `What is consciousness?` | LLM answer |
| `MORE` | `MORE` | Next page of a long answer |
| `PRICE` | `PRICE BTC NGN` | Crypto price in USD or NGN |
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
pytest -q                    # all tests (~75, fast)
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
5. The backend registers the inbound webhook automatically on startup at `https://ouija.fadeapp.xyz/webhook/sms`. You can verify under **Settings → Webhooks → Registered webhooks** in the app.
6. Ensure the G21 has a SIM inserted, SMS permissions granted, and stays connected to WiFi or mobile data.

---

## License

Apache-2.0 — see [LICENSE](LICENSE).
