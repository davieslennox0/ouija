# Ouija — Tasks

Tasks are ordered by dependency. Each task is self-contained and ends with a passing test or a manually verifiable checkpoint.

---

## Task 1 — Project scaffold and config

**Goal:** Repo layout, virtualenv, `.env.example`, git init.

Steps:
1. Create directory structure: `backend/app/handlers/`, `backend/tests/`, `frontend/`.
2. Create `backend/requirements.txt` with pinned deps:
   - `fastapi`, `uvicorn[standard]`, `sqlmodel`, `httpx`, `openai`, `apscheduler`, `dateparser`, `hypothesis`, `pytest`, `pytest-asyncio`, `python-dotenv`
3. Create `.env.example` with all variables from REQ-11 (no real values).
4. Create `LICENSE` (Apache-2.0).
5. `git init`, initial commit including `.kiro/`.

Verification: `python -m pytest backend/tests/ -q` exits 0 (no tests yet, just collection).

---

## Task 2 — SMS length guard (`sms_guard.py`) + Hypothesis tests

**Goal:** The most critical module; build and prove it correct before anything else.

Steps:
1. Implement `backend/app/sms_guard.py`:
   - `GSM7_CHARS` frozenset (full GSM-7 basic charset, 128 chars).
   - `is_gsm7(text) -> bool`
   - `strip_non_sms(text) -> str` — strips markdown symbols (`*_#\`` and similar), emoji (Unicode ranges), leading/trailing whitespace. Preserves Latin and non-Latin text (Yoruba diacritics, Arabic, etc.) since those may be valid translation output.
   - `encode(text) -> list[str]` — per design spec.
2. Write `backend/tests/test_sms_guard.py`:
   - Property: `encode(s)` always returns 1 or 2 strings.
   - Property: each string's byte length ≤ segment limit for its encoding.
   - Property: no markdown/emoji chars in any segment (use `st.text()` including emoji strategy).
   - Property: if `encode(original)` returned 2 segments with "Reply MORE", a second `encode` of the remaining text reconstructs the full content.
   - Unit: specific strings (GSM-7 boundary at 160, 161, 306, 307 chars; a Yoruba string; a string with emoji).
3. Run tests; iterate until all pass.

Verification: `pytest backend/tests/test_sms_guard.py -v` — all pass.

---

## Task 3 — Database models (`models.py`)

**Goal:** SQLModel table definitions and DB init.

Steps:
1. Implement `backend/app/models.py` with `Event`, `Memory`, `RateLimit`, `Paging` tables per design.
2. Implement `backend/app/db.py`: `get_engine()`, `create_tables()`, `get_session()` dependency.
3. Write a minimal test: create all tables against a `:memory:` SQLite DB, insert and retrieve one row per table.

Verification: `pytest backend/tests/test_models.py -v` passes.

---

## Task 4 — Memory helpers (`memory.py`)

**Goal:** Phone hashing, context retrieval, turn saving, forget.

Steps:
1. Implement `backend/app/memory.py` per design.
2. Tests:
   - `phone_hash` is deterministic and never equals the raw number.
   - `get_context` returns at most 6 turns, excludes rows > 24h old.
   - `save_turn` with 7 turns keeps only the last 6.
   - `forget` deletes all rows for the number.

Verification: `pytest backend/tests/test_memory.py -v` passes.

---

## Task 5 — Rate limiter (`rate_limit.py`)

**Goal:** Sliding window rate limit.

Steps:
1. Implement `backend/app/rate_limit.py` per design.
2. Tests:
   - 10 calls within a minute: all return True.
   - 11th call within same minute: returns False.
   - Calls outside the 60-minute window don't count.

Verification: `pytest backend/tests/test_rate_limit.py -v` passes.

---

## Task 6 — Gateway client (`gateway.py`)

**Goal:** Async outbound SMS send + webhook registration.

Steps:
1. Implement `backend/app/gateway.py` with `SMSGateway` class using `httpx.AsyncClient`.
2. Tests (use `respx` to mock HTTP):
   - `send()` posts the correct payload to the correct URL with Basic Auth.
   - Non-2xx response raises `GatewayError`.
   - `register_webhook()` posts correct payload.

Verification: `pytest backend/tests/test_gateway.py -v` passes.

---

## Task 7 — Command parser

**Goal:** Parse all command types from raw SMS text.

Steps:
1. Implement `backend/app/parser.py` with `parse_command(text: str) -> tuple[str, dict]`.
2. Tests:
   - `"ask what is life"` → `("ASK", {"question": "what is life"})`
   - `"What is life"` (no prefix) → `("ASK", {"question": "What is life"})`
   - `"PRICE BTC NGN"` → `("PRICE", {"symbol": "BTC", "currency": "NGN"})`
   - `"PRICE eth"` → `("PRICE", {"symbol": "eth", "currency": "USD"})`
   - `"REMIND 6pm pick up kids"` → `("REMIND", {"time_str": "6pm", "text": "pick up kids"})`
   - `"REMIND in 2 hours call doctor"` → `("REMIND", ...)`
   - `"TRANSLATE yoruba Good morning"` → `("TRANSLATE", {"lang": "yoruba", "text": "Good morning"})`
   - `"help"` → `("HELP", {})`
   - `"FORGET"` → `("FORGET", {})`
   - `"MORE"` → `("MORE", {})`

Verification: `pytest backend/tests/test_parser.py -v` passes.

---

## Task 8 — ASK handler

**Goal:** LLM call with memory context.

Steps:
1. Implement `backend/app/handlers/ask.py`.
2. The LLM client is created from env vars; expose a `get_llm_client()` function.
3. Tests (mock the OpenAI client):
   - Correct messages array is passed (system prompt + context + user turn).
   - Response is saved to memory.
   - Return value is a plain string.

Verification: `pytest backend/tests/test_ask.py -v` passes.

---

## Task 9 — PRICE handler

**Goal:** CoinGecko price lookup.

Steps:
1. Implement `backend/app/handlers/price.py` with in-process coin list cache (TTL 10 min).
2. Tests (mock HTTP with `respx`):
   - Known symbol returns formatted price string.
   - Unknown symbol returns a helpful error string.
   - NGN currency works.

Verification: `pytest backend/tests/test_price.py -v` passes.

---

## Task 10 — REMIND handler

**Goal:** Schedule reminder SMS.

Steps:
1. Implement `backend/app/handlers/remind.py` using `dateparser` and APScheduler.
2. `backend/app/scheduler.py`: create APScheduler instance with `SQLAlchemyJobStore`.
3. Tests:
   - `"6pm"` schedules a job at today 18:00 Lagos.
   - `"in 2 hours"` schedules ~2h from now.
   - Unparseable time returns error string without scheduling.

Verification: `pytest backend/tests/test_remind.py -v` passes.

---

## Task 11 — TRANSLATE handler

**Goal:** LLM-based translation.

Steps:
1. Implement `backend/app/handlers/translate.py`.
2. Tests (mock LLM):
   - Valid lang returns translated string.
   - Invalid lang returns error string without LLM call.

Verification: `pytest backend/tests/test_translate.py -v` passes.

---

## Task 12 — HELP and FORGET handlers

**Goal:** Simple handlers.

Steps:
1. `backend/app/handlers/help.py`: return a fixed string listing commands, fits in one GSM-7 segment (≤160 chars).
2. `backend/app/handlers/forget.py`: call `memory.forget()`, return confirmation string.
3. Tests: both return strings; FORGET deletes memory rows.

Verification: `pytest backend/tests/test_help_forget.py -v` passes.

---

## Task 13 — SSE events (`events.py`)

**Goal:** Broadcast and consume SSE.

Steps:
1. Implement `backend/app/events.py` per design.
2. Test: broadcast an event, verify a connected queue receives it.

Verification: `pytest backend/tests/test_events.py -v` passes.

---

## Task 14 — FastAPI main app (`main.py`)

**Goal:** Wire all modules into the full request flow.

Steps:
1. `backend/app/main.py`:
   - Lifespan: `create_tables()`, `scheduler.start()`, `gateway.register_webhook()`, `scheduler.add_job(cleanup_old_data, "interval", hours=1)`.
   - `POST /webhook/sms`: auth check → idempotency → rate limit → parse → handler → `encode()` → `gateway.send()` per segment → `events.broadcast()` → return 200.
   - `GET /events`: SSE stream via `EventSourceResponse` (using `sse-starlette`).
   - `GET /health`: `{"status": "ok"}`.
   - Mount `frontend/dist/` as `StaticFiles(html=True)` at `/`.
2. Integration test (using `httpx.AsyncClient` against `app`):
   - Invalid webhook token → 401.
   - Duplicate `messageId` → 200, no processing.
   - Valid HELP webhook → 200, no LLM call.

Verification: `pytest backend/tests/test_main.py -v` passes.

---

## Task 15 — Frontend scaffold

**Goal:** React + Vite + TypeScript project with working dev server.

Steps:
1. `cd frontend && npm create vite@latest . -- --template react-ts`.
2. Install deps: no extra UI libraries (keep lean); just standard Vite + React + TypeScript.
3. Add `vite.config.ts` with proxy for `/events` and `/webhook` to `localhost:8000` (dev only).
4. Verify `npm run build` produces `frontend/dist/`.

Verification: `npm run build` exits 0.

---

## Task 16 — Frontend: Ouija board UI

**Goal:** The visual centrepiece for the demo.

Steps:
1. `Board.tsx`: SVG Ouija board.
   - Letters A–M in top arc, N–Z in bottom arc.
   - Digits 0–9 in centre row.
   - YES top-left, NO top-right, GOODBYE bottom-centre.
   - Pre-compute `(cx, cy)` for each character and store in a `const POSITIONS: Record<string, {x: number, y: number}>`.
   - Planchette: a styled `<circle>` with CSS `transition: cx 0.08s, cy 0.08s`.
2. `useSSE.ts`: connect to `/events`, parse JSON, expose `events` array and `currentText` string.
3. When a new `outbound` event arrives, animate the planchette through each character of `event.text` at 80ms intervals using `setInterval`.
4. After the last character, move the planchette to GOODBYE after 2 seconds.
5. Dark theme: near-black background (`#0a0a0a`), dark wood / parchment board (`#1a1208`), amber letter colour (`#c8a84b`), glowing planchette (`drop-shadow` filter).

Verification: Run `npm run dev`, open browser, mock an SSE event in the console — planchette moves.

---

## Task 17 — Frontend: side panel

**Goal:** Live event table for the demo.

Steps:
1. `SidePanel.tsx`: scrollable table with columns:
   - Number (masked)
   - Command
   - Latency (ms)
   - Tokens
   - Segments
   - Time
2. Newest row appears at the top; keep last 50 rows.
3. Row fade-in animation via CSS `@keyframes`.

Verification: Panel renders and updates on SSE events.

---

## Task 18 — Deployment config

**Goal:** pm2 + Caddy config files; deploy instructions.

Steps:
1. `ecosystem.config.js` per design.
2. `Caddyfile` per design (placeholder `<domain>`).
3. `README.md`:
   - Problem statement (2 paragraphs).
   - Mermaid architecture diagram (copy from design.md).
   - How to run locally (venv, `uvicorn`, `npm run dev`).
   - How to deploy (venv, build frontend, pm2, Caddy).
   - G21 gateway setup: install app, cloud mode, register webhook URL, copy credentials to `.env`.
4. `KIRO.md`: write-up of spec/steering/hooks workflow.
5. `DEMO.md`: 3-minute script.

Verification: README is complete; `pm2 start ecosystem.config.js` works on VPS (manual check).

---

## Task 19 — Kiro hooks

**Goal:** Automated pytest on file save.

Steps:
1. Create `.kiro/hooks/test-on-save.md`:
   - Trigger: file save of `backend/**/*.py`
   - Action: run `pytest backend/tests/ -q --tb=short`
2. Create `.kiro/hooks/property-test-on-sms-voice-save.md`:
   - Trigger: file save of `.kiro/steering/sms-voice.md`
   - Action: run `pytest backend/tests/test_sms_guard.py -v`

Verification: Save a `.py` file, observe pytest output in Kiro.

---

## Task 20 — End-to-end smoke test + final polish

**Goal:** Everything wired together; demo-ready.

Steps:
1. With real credentials in `.env`, start the backend.
2. Send a test SMS from the C71 to the G21 gateway number.
3. Verify: answer arrives on C71, séance room animates.
4. Test PRICE, REMIND (set a 2-min reminder), TRANSLATE, HELP, FORGET.
5. Verify rate limit: send 11 messages rapidly, confirm the 11th gets the rate-limit reply.
6. Verify MORE paging with a deliberately long answer.
7. Fix any issues found.
8. Final `git commit` with all files including `.kiro/`.

Verification: Demo script in `DEMO.md` runs in under 3 minutes without errors.

---

## Dependency order

```
1 (scaffold)
├─ 2 (sms_guard) ← independent, build first
├─ 3 (models)
│   ├─ 4 (memory)
│   └─ 5 (rate_limit)
├─ 6 (gateway)
├─ 7 (parser)
│   ├─ 8 (ask) ← needs parser + memory
│   ├─ 9 (price)
│   ├─ 10 (remind) ← needs scheduler
│   ├─ 11 (translate)
│   └─ 12 (help + forget) ← needs memory
└─ 13 (events)
    └─ 14 (main) ← needs all of the above
        ├─ 15 (frontend scaffold)
        │   ├─ 16 (board UI)
        │   └─ 17 (side panel)
        └─ 18 (deploy config)
            └─ 19 (hooks)
                └─ 20 (smoke test)
```
