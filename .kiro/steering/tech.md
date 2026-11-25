# Tech
- Backend: Python 3.12, FastAPI, SQLite (SQLModel), APScheduler for reminders.
- LLM: OpenAI-compatible client. Env: LLM_BASE_URL=https://api.cerebras.ai/v1, LLM_API_KEY, LLM_MODEL=gpt-oss-120b. Provider must be swappable via env only.
- SMS: SMS Gateway for Android (sms-gate.app) cloud mode — inbound via webhook (sms:received), outbound via its REST API. Verify current API docs before coding.
- Prices: CoinGecko free API (crypto + USDT/NGN).
- Séance room: React + Vite + TS, live feed over SSE.
- Tests: pytest + Hypothesis (property-based). Deploy: pm2 + Caddy on existing Vultr VPS.
- VPS is tight: ~1GB RAM, limited disk. Keep dependencies lean; no Docker.
