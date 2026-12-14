---
name: nse-entry
description: >-
  NSE Entry Timer. Watches one NSE stock or index (NIFTY BANK) bar by bar and
  says the moment to get in: the first completed 5-minute bar that CLOSES
  above the opening range high (or below the low for a short), or beyond a
  level you give, inside your entry window, with an optional volume check.
  Says not_open, waiting (and how far), triggered (time and price) or
  expired, and writes trader/entry.json for nse-exit. Never places an order.
  Use when the user says "tell me when to get in", "watch RELIANCE", "has it
  broken out", "did it break the opening range", "entry signal", "time my
  entry", "watch Bank Nifty for a breakout".
argument-hint: "[SYMBOL] [--side long|short] [--setup orb|level]"
---

# nse-entry

```bash
python3 "${CLAUDE_SKILL_DIR}/entry.py" check RELIANCE                    # ORB long, 15-min range
python3 "${CLAUDE_SKILL_DIR}/entry.py" check RELIANCE --side short
python3 "${CLAUDE_SKILL_DIR}/entry.py" check SBIN --setup level --level 1150
python3 "${CLAUDE_SKILL_DIR}/entry.py" check "NIFTY BANK" --side both    # for nse-banknifty: up = CE, down = PE
python3 "${CLAUDE_SKILL_DIR}/entry.py" check RELIANCE --refresh          # fetch today's bars first (Kite REST / Yahoo)
python3 "${CLAUDE_SKILL_DIR}/entry.py" watch RELIANCE --every 60         # loop until triggered or expired
```

## Fresh bars

The answer is only as fresh as the last bar in `trader/data`. Before each
check either use `--refresh` (Kite REST if keys are set, else Yahoo, which
lags) or pull today's bars through the Kite MCP: `market` `mode=historical`
for today from 09:15, save the result, then
`python3 "${CLAUDE_SKILL_DIR}/../nse-data/kitedata.py" import FILE --symbol RELIANCE --interval 5minute`.
Only completed bars count: a 5-minute bar that started at 10:10 is
complete at 10:15.

## Rules

- The opening range is the first `or_minutes` (15 by default) from 09:15.
- A cross before the entry window opens (09:30 by default) does not count;
  after the window closes (14:30) the setup is expired.
- Long, short, or `--side both` (whichever breaks first). Always use
  `--side both` for Bank Nifty: an upside break means a CE, a downside break
  a PE. Stock shorts need `allow_short` (on by default) and are MIS only.
- Report the state in one line, the reason in a second. On TRIGGERED, hand
  off to `/nse-exit` straight away: the stop comes before the order.
