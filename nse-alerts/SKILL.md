---
name: nse-alerts
description: >-
  NSE Price Alerts. Rings once when a price, your stop, your target, a
  percent move from the previous close or a time of day hits, and knows NSE
  hours, holidays and Zerodha's square-off times. Turns the trade plan into
  three alerts at once (stop, target, flat-by). Works for stocks and Bank
  Nifty option premiums. Quotes come from Kite REST, Yahoo, or Kite MCP
  quotes imported into trader/prices.json. Use when the user says "alert me
  when", "tell me if RELIANCE hits", "watch my stop", "watch my trade",
  "remind me to close by 3:15", "is the market open today", "next holiday",
  or right after an entry fills.
argument-hint: "[status | add | check | list]"
---

# nse-alerts

```bash
python3 "${CLAUDE_SKILL_DIR}/alerts.py" status
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --from-plan
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add RELIANCE --above 1300 --note "breakout"
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add SBIN --pct 2
python3 "${CLAUDE_SKILL_DIR}/alerts.py" add --at 15:10 --note "flatten everything"
python3 "${CLAUDE_SKILL_DIR}/alerts.py" check
python3 "${CLAUDE_SKILL_DIR}/alerts.py" check --offline
python3 "${CLAUDE_SKILL_DIR}/alerts.py" list
```

## Checking while a trade is open

- With Kite keys: `check` fetches live quotes itself.
- Through the Kite MCP: call `market` `mode=ltp` (or `quote`) for the
  symbols (`NFO:BANKNIFTY26DEC64400CE` for an option), save the result,
  `kitedata.py import-quotes FILE`, then `check --offline`.
- Yahoo has no option quotes and lags; say so if it is the source.

For repeated checks during the session, offer a scheduled check every few
minutes rather than a long loop in the chat. When a stop or target rings,
tell the user what to do next (the script prints it) and go to `/nse-broker`.
