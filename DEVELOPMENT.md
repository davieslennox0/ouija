# DEVELOPMENT.md: how Ouija was built

How Ouija was built. For a detailed write-up of the Kiro workflow (steering, spec, hooks, the four bugs Hypothesis found), see [KIRO.md](KIRO.md).

---

## Phase 1: built with Kiro (spec-first)

Most of Ouija was built in Kiro, following its spec-driven workflow:

- **Steering docs:** product context, SMS voice rules (GSM-7/UCS-2 limits, 2-segment max, plain text) and tech-stack constraints, injected into every session.
- **Spec:** requirements, design and a 20-task plan written and reviewed before any code. Kiro checked the real SMS Gateway for Android API first, which corrected the webhook payload field (`sender`, not `phoneNumber`) and the HMAC-SHA256 auth scheme.
- **Tasks 1–19,** executed in dependency order, each with a verification step:
  - scaffold, SMS guard, models/DB, memory, rate limit, gateway client, parser
  - handlers (ASK, PRICE, REMIND, TRANSLATE, HELP, FORGET, MORE), scheduler, SSE
  - FastAPI app with integration tests
  - React + Vite séance room (board, planchette, side panel)
  - deploy config (Caddy, pm2), README, DEMO.md
- **Hooks:** tests re-run on every `.py` save; SMS-guard property tests re-run whenever the SMS voice steering file changes.
- **Property tests:** Hypothesis tests on the SMS encoder found four real bugs (emoji ranges, control characters, carriage returns and more). See KIRO.md.

Early live-test fixes were also made in Kiro: the reply-loop filter, outbound SIM pinning, HELP without angle brackets, Caddy SSE flushing, and the **OUIJA summon word** privacy filter (texts without it are never processed, stored or published).

## Phase 2: final live-test fixes and features

Live SMS testing on 2026-12-02 found further bugs, which were fixed, tested and deployed:

- **Webhook dedupe.** Every restart had registered another `sms:received` webhook, so there were 6 and each SMS was answered 6 times. The 5 duplicates were deleted. Registration now lists existing webhooks first, removes duplicates, and never re-creates one.
- **Idempotency.** A persisted SQLite seen-set of gateway `messageId`s is claimed before processing.
- **Single-message send.** Each reply is one gateway message of at most 2 segments. MORE overflow now starts exactly where the reply stopped, which fixed old text reappearing in new replies. Stale MORE buffers are cleared.
- **Price mapping.** BTC/ETH/SOL/USDT/gold map to the correct CoinGecko IDs. "BTC" had resolved to a worthless token and replied `$0.00`. Errors and zero prices now reply "The spirits cannot read the markets right now." Prices are cached for 60s.
- **Natural-language price routing,** plus an output guard so the LLM never states prices.
- **Séance room.** The board was re-laid out (arc-length letter spacing, no overlaps, readable at 380px), and the ghostly incoming question now fades in before the answer is spelled.
- **Live knowledge.** The Lagos date goes into every prompt, a freshness router picks out current-events questions, and those go through a source chain: Wikipedia → Google News RSS → GDELT → Tavily (capped), with sources cited. Also adds the `OUIJA NEWS <topic>` command.

## Testing

```bash
cd backend && timeout 300 pytest -q
```

227 tests: unit, integration (signed webhooks through the FastAPI app) and Hypothesis property tests. Every external service (SMS gateway, CoinGecko, Wikipedia, Google News, GDELT, Tavily, LLM) is mocked.
