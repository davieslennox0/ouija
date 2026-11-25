# KIRO.md — How Kiro built Ouija

## Overview

Ouija was built spec-first using Kiro's steering, spec, hooks, and property-testing workflow. This document records how each Kiro feature was used and what it caught.

---

## Steering docs

Three workspace-level steering files in `.kiro/steering/` are injected into every Kiro session:

- **product.md** — project context, target users, demo setup, deadline
- **sms-voice.md** — hard limits on SMS format (plain text, GSM-7/UCS-2 limits, 2-segment max, sign-off style)
- **tech.md** — stack constraints (Python 3.12, FastAPI, SQLModel, APScheduler, OpenAI-compatible LLM, SMS Gateway for Android cloud mode, CoinGecko, React+Vite)

These run silently in the background. When writing the SMS guard, Kiro already knew the 153/67 concat limits and the "Reply MORE" paging requirement without being told again. When writing the LLM system prompt, Kiro knew to forbid medical/financial advice. Steering is the difference between a scaffold that fits the project and one that has to be refactored later.

---

## Spec

The spec lives in `.kiro/specs/ouija/` as three files:

- **requirements.md** — 14 requirement groups, each traceable to a build decision
- **design.md** — module-level design: `encode()` algorithm, gateway client, SSE architecture, Ouija board SVG layout, deploy layout
- **tasks.md** — 20 tasks in dependency order, each with a verification step

Before writing a line of code, Kiro fetched the SMS Gateway for Android API docs to verify the actual webhook payload shape. The initial spec had `payload.phoneNumber`; the real field is `payload.sender`. It also confirmed HMAC-SHA256 signing (X-Signature + X-Timestamp headers) is supported — correcting a draft assumption about custom header auth.

The spec was reviewed by the user before any code was written. One steering change came in during Task 1 build: webhook auth method. Because the spec already existed as a document, the fix was a targeted edit to REQ-1.2 and design.md — no code had to change.

---

## Hooks

Two hooks in `.kiro/hooks/`:

- **test-on-save** — runs `pytest backend/tests/ -q --tb=short` on every `.py` file save
- **property-test-on-sms-voice-save** — runs `pytest backend/tests/test_sms_guard.py -v` when `sms-voice.md` changes

The second hook matters: if the SMS voice rules change (e.g. segment limits), the property tests immediately re-run to verify the guard still satisfies them.

---

## Hypothesis property tests — four bugs found

Task 2 built the SMS guard (`sms_guard.py`) and its Hypothesis test suite before any other module. Hypothesis found four real bugs by generating inputs a human would never write.

### Bug 1 — Emoji regex missed Symbols for Legacy Computing block

**Input that triggered it:** `'🯰'` (U+1FBF0, "Segmented Digit Zero")

**Category:** Unicode `No` (Number, other) — not in any of the emoji ranges I listed.

**What happened:** `encode('🯰')` returned `['🯰']` — the character survived stripping. The test `_has_emoji(seg)` caught it because U+1FBF0 is visually a segmented-display digit glyph, not a letter, and would render as a replacement box on a feature phone.

**Fix:** Extended `_EMOJI_RE` to cover `\U0001FB00–\U0001FBFF` (Symbols for Legacy Computing, the full block containing chess pieces, dominos, and segmented-display characters).

---

### Bug 2 — Control characters not stripped (`\x1f`, others)

**Input that triggered it:** `'0' * 94 + '\n' + '\x1f' + '0' * 296 + non-gsm-chars`

**What happened:** `strip_non_sms` collapsed `\n` to a space but left `\x1f` (ASCII Unit Separator) in the cleaned text. The paging reconstruction test joined seg1 + " " + seg2_content and compared to `cleaned`, but `cleaned` had `\x1f` at that position — the strings didn't match even though the encode output was correct.

This exposed a real SMS delivery bug: `\x1f` sent in an SMS would corrupt the message on most handsets.

**Fix:** Added `re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', '', text)` to strip the full C0 and C1 control-character ranges (preserving HT, LF, CR which are collapsed to spaces in the next step).

---

### Bug 3 — `\r` (carriage return) not normalised

**Input that triggered it:** `'0' * 10 + '\n\r' + '0' * 390`

**What happened:** `\r` was not in the original `[\x00-\x08\x0b\x0c\x0e-\x1f]` strip range (it's `\x0d`, which I had excluded intending to keep CR). The subsequent collapse regex `r'[ \t\n]+'` also didn't include `\r`, so a bare `\r` survived into `cleaned`. Same class of bug as #2 — invisible character in output.

**Fix:** Changed the whitespace-collapse regex to `r'[ \t\r\n]+'` to include CR, then separately moved to `r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]'` for control-char stripping so `\r` and `\n` are handled by the collapse step.

---

### Bug 4 — Non-breaking space (`\xa0`) and Unicode whitespace not normalised

**Input that triggered it:** `'0' * 48 + '\r\xa0' + '0' * 350 + latin-ext + private-use-area`

**What happened:** `\xa0` (U+00A0, non-breaking space) is not ASCII space (`\x20`) and is not a GSM-7 character. After bug 3 was fixed, `\r` got collapsed but `\xa0` survived as a literal character in `cleaned`. When the paging test compared `cleaned_norm.startswith(combined_norm)`, position 49 of `cleaned` was `\xa0` but position 49 of `combined` was `0` (the next digit), so the prefix check failed.

This is also a real SMS bug: `\xa0` in an SMS forces UCS-2 encoding for the entire message, halving the available characters. Silently leaving it in the output would cause wrong encoding detection.

**Fix:** Added `re.sub(r'[^\S\n\r ]+', ' ', text)` before the main whitespace collapse — this converts all Unicode whitespace variants (`\xa0`, `\u2009` thin space, `\u3000` ideographic space, etc.) to regular ASCII space, which the subsequent collapse then handles.

---

## Why property tests caught these and unit tests wouldn't have

All four inputs are characters that appear in Unicode's outer planes or in the C0/C1 control range — no human writing SMS test cases thinks to include U+1FBF0 or `\x1f`. Hypothesis's character strategy covers all Unicode categories systematically. The bugs were caught within the first 500 examples on each property.

The paging property (`test_paging_reconstructs_full_content`) was especially valuable because it formalised the invariant precisely: *the content of segments 1 and 2 (minus the "Reply MORE" suffix) must be a character-level prefix of the cleaned input*. Writing that invariant forced clarity about what "paging" actually guarantees and surfaced all four bugs as violations of it.

---

## Lessons

1. Build the most-constrained pure-function module first, test it to death, then wire everything else to it. The SMS guard is called on every outbound message — a bug there corrupts every reply.
2. Hypothesis shrinks inputs to the minimal failing case automatically. Bug 1's minimal input was a single character. That makes the root cause obvious immediately.
3. Steering docs pay off when requirements cross module boundaries. The `is_gsm7` / UCS-2 split in the guard directly reflects the sms-voice.md limits — no translation needed because both were written from the same source.
