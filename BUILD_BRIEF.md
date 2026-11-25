Create a spec for Ouija using the steering docs. Generate requirements, design, then tasks, and build it task by task.

## Core flow
Inbound SMS webhook → parse command → handler → reply text → SMS length guard → send via gateway API → log event to séance feed.

## Commands (case-insensitive; anything unrecognised = ASK)
- ASK <question> / free text → LLM answer, obeying sms-voice.md
- MORE → next page of the last long answer
- PRICE <SYMBOL> [NGN|USD] → CoinGecko price
- REMIND <time> <text> → schedule outbound SMS (Africa/Lagos timezone; parse "6pm", "tomorrow 8am", "in 2 hours")
- TRANSLATE <yoruba|igbo|hausa|pidgin> <text>
- HELP → command list in one SMS
- FORGET → wipe this number's memory

## Memory & safety
- Per-number rolling memory: last 6 turns, expires after 24h.
- Rate limit: 10 inbound/hour per number; friendly SMS when exceeded.
- Store phone numbers hashed (SHA-256 + salt); séance feed shows masked numbers (e.g. +234****1234).
- Webhook auth: verify gateway signature/secret; reject unsigned requests.

## SMS length guard (most important module)
- Pure function: encode(text) → segments[], detects GSM-7 vs UCS-2, splits on word boundaries, appends "Reply MORE" when truncated.
- Hypothesis property tests: for ANY input string the guard returns ≤2 segments, each within the limit for its encoding, no markdown/emoji survives, paging reconstructs the full text.

## Séance room (web, the demo's visual)
- Dark candle-lit Ouija board UI. Live SSE feed: incoming question appears, then the planchette glides letter-by-letter spelling the reply.
- Side panel: masked number, command, latency, LLM tokens, segments sent.

## Hooks (create in .kiro/hooks)
- On save of any backend .py file → run pytest.
- On save of sms-voice.md → re-run the property tests.

## Deliverables
- Apache-2.0 LICENSE, README (problem, architecture mermaid diagram, how to run, how the G21 gateway is set up), KIRO.md write-up of how specs/steering/hooks/property tests/MCP were used.
- DEMO.md: 3-min script — C71 texts a question, G21 relays, séance room spells the answer, SMS lands on C71; then PRICE, REMIND, TRANSLATE; close on the "no data, any phone" pitch.
- Deploy: API at ouija.<domain> behind Caddy, séance room served by the same app. Commit .kiro/ (never gitignore it).
- Ask me for: Cerebras API key, SMS gateway credentials, domain. Don't block on them — use .env placeholders and keep building.
