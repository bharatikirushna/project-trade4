---
name: nse-risk
description: >-
  NSE Risk Manager. Checks every order in trader/orders.json against your
  rules before it can reach Zerodha and prints PASS or BLOCK with reasons:
  trading day, entry window, 30 minutes before Zerodha's 15:25/15:26
  square-off, blocked list, MIS product, shorts allowed, LIMIT orders, a stop
  on the right side, reward:risk, loss at the stop with charges (from the
  worse of plan and live price) within your max, the day's total risk within
  the daily limit, trades per day, margin within free cash, distance from the
  circuit limit, duplicates, and for options whole lots, freeze quantity and
  buying only. Exits are never blocked by day limits. Use when the user says
  "check my order", "is this safe", "risk check", "can I take this trade",
  or before nse-broker, always.
argument-hint: "[--orders path]"
---

# nse-risk

```bash
python3 "${CLAUDE_SKILL_DIR}/check.py"
python3 "${CLAUDE_SKILL_DIR}/check.py" --orders trader/orders.json
```

Exit code 0 when everything passed, 2 when anything was blocked. Verdicts go
to `trader/state/risk.json`, keyed by each order's fingerprint; nse-broker
only offers an order whose exact fingerprint passed today, so any change to
an order means checking it again.

## How to report

- Lead with the entry's verdict. On BLOCK, quote the failing rules word for
  word and stop there: do not suggest loosening a rule to get the trade
  through. The user can change their own config; say which field it is.
- Refresh `trader/prices.json` first when the market is open
  (`kitedata.py quotes SYMBOL`, or a Kite MCP quote imported with
  `kitedata.py import-quotes`), so the live-price and circuit checks run.
- Run `python3 "${CLAUDE_SKILL_DIR}/../nse-news/news.py" ban` in the morning so
  F&O-ban names are flagged.
