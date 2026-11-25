# Ouija — 3-Minute Demo Script

**Setup:** Nokia G21 on a stand (gateway), POCO C71 in hand (user), séance room open in browser.

---

## 0:00 — The pitch (20 seconds)

> "This is Ouija. Any phone, any network, 2G is fine. Text a number — the spirits answer. No app, no data plan, no smartphone. Watch."

---

## 0:20 — Ask a question

On the C71, text:

```
What is the meaning of life?
```

**What to show:**
- The séance room shows the question appear in the side panel.
- The planchette glides across the board spelling the answer letter by letter.
- The SMS lands on the C71.

> "One SMS in, one SMS back. That's the whole thing."

---

## 1:00 — PRICE

Text from C71:

```
PRICE BTC NGN
```

**Expected reply:**
```
BTC: 108,432,000 NGN
```

> "Real-time crypto price. Useful if you're trading on a feature phone in Lagos."

---

## 1:20 — REMIND

Text from C71:

```
REMIND in 2 minutes séance demo done
```

**Expected reply:**
```
Noted. The spirits will whisper at [time] Lagos time.
```

> "Set it and forget it. The reminder arrives as an SMS — no app running on your phone."

*(Two minutes later the reminder SMS arrives — if timing works out, let it land live.)*

---

## 1:45 — TRANSLATE

Text from C71:

```
TRANSLATE yoruba Good morning my friend
```

**Expected reply** (Yoruba, possibly UCS-2):
```
Ẹ káàárọ̀ ọrẹ mi
```

> "Yoruba. Igbo, Hausa, Pidgin also work."

---

## 2:10 — The 'no data' pitch

> "The user phone never touched the internet. That SMS went over 2G cellular to the Nokia, which relayed it to our server over WiFi. The AI answer came back the same way. Total data cost to the user: zero bytes."

---

## 2:25 — Close on séance room

Point to browser:

> "The séance room is for the demo — shows what's happening live. In production it's just SMS, end to end. Any phone, anywhere."

---

## 2:35 — Done

Total time: under 3 minutes.

---

## Fallback if SMS is slow

- Have a pre-recorded screen recording of the SMS exchange as backup.
- The séance room SSE feed works independently — can demo that even if SMS delivery is delayed.

---

## Commands cheat sheet (for live demo)

| Text | Expected |
|---|---|
| `What is life?` | LLM answer |
| `PRICE BTC NGN` | Bitcoin price in naira |
| `PRICE ETH` | Ethereum price in USD |
| `REMIND in 2 minutes test` | Scheduled confirmation |
| `TRANSLATE yoruba Hello` | Yoruba translation |
| `TRANSLATE pidgin How are you?` | Pidgin translation |
| `HELP` | Command list |
| `FORGET` | Memory cleared |
