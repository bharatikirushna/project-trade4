---
name: nse-banknifty
description: >-
  Bank Nifty options on the NSE Day Trader chain. Picks the at-the-money
  monthly CE (long) or PE (short) from a Kite MCP option chain with the real
  lot size and freeze quantity, plans a premium-point stop and target (25 and
  50 by default), sizes in whole lots so the loss at the stop with charges
  (Rs 20 a side, 0.15% STT on the sell) fits your max loss, writes BUY
  orders with an SL (stop-limit) stop, enforces an options window (09:15-10:30),
  warns on expiry day, and maps the plan onto Bank Nifty index bars for the
  Time Machine. Buying only. Use when the user says "Bank Nifty", "BNF
  scalp", "ATM call", "ATM put", "banknifty option", "which strike", "how
  many lots", "nifty bank breakout".
argument-hint: "[expiry | pick | plan --premium P | replay-plan]"
---

# nse-banknifty

```bash
python3 "${CLAUDE_SKILL_DIR}/bnf.py" expiry
python3 "${CLAUDE_SKILL_DIR}/bnf.py" pick --spot 64391.65 --side long --chain trader/mcp/bnf_chain.json
python3 "${CLAUDE_SKILL_DIR}/bnf.py" from-entry --chain trader/mcp/bnf_chain.json   # after nse-entry on "NIFTY BANK"
python3 "${CLAUDE_SKILL_DIR}/bnf.py" plan --premium 907.8 --write
python3 "${CLAUDE_SKILL_DIR}/bnf.py" plan --premium 907.8 --sl-points 20 --target-points 40 --lots 1 --write
python3 "${CLAUDE_SKILL_DIR}/bnf.py" replay-plan --write
python3 "${CLAUDE_SKILL_DIR}/../nse-timemachine/timemachine.py" run --plan trader/plan_index.json
```

## The flow

1. Direction first: run nse-entry with `check "NIFTY BANK" --side both
   --refresh`. An upside break picks the ATM CE, a downside break the ATM PE;
   `from-entry` reads the side from trader/entry.json. Never check only one
   side unless the user asks. (Or take the spot from the Zerodha MCP `ltp`
   for `NSE:NIFTY BANK` and `pick --side long|short`.)
   Without a chain file, pass the lot size: `plan --premium P --lot-size 30`.
2. Chain: `market` `mode=option_chain`, `underlying=BANKNIFTY`. The chain
   pages by strike from the lowest; page with `from`/`limit` to the 3 strikes
   around the spot (round to 100) and save that page to
   `trader/mcp/bnf_chain.json`. Then `pick` (or `from-entry`).
3. Premium: `market` `mode=ltp` for `NFO:<tradingsymbol>`, then
   `plan --premium P --write`. It writes `orders.json` and `plan.json`.
4. Optional: `replay-plan --write` and the Time Machine on Bank Nifty
   5-minute bars (delta 0.5 by default; approximate, as delta and decay drift).
5. `/nse-risk` (options window, whole lots, freeze quantity, buying only),
   then `/nse-broker`. `/nse-alerts add --from-plan` watches the premium.

## Why 25 / 50

The default was 15 / 30 until 14 Dec 2026. On 62 sessions of Kite data, one
5-minute bar on an ATM Bank Nifty option normally swings about 44 premium
points in the first hour, so a 15-point stop was taken out by noise. 25 / 50
won 53% of 45 signals (15 / 30: 47%) and averaged +0.46R after charges
(15 / 30: +0.22R), positive in both halves. Breakeven moves, trailing stops,
range-scaled stops, gap filters and time exits were tested and did not
improve on it (research/bnf_orb_variants.py). With a Rs 1,500 max loss it
sizes to 1 lot. These are estimates from index moves; paper results decide.

## Facts used

- Bank Nifty has monthly expiries only, the last Tuesday (moved earlier on
  a holiday); December 2026 expires Tue 29 Dec. Expiring contracts stop at
  15:30 on expiry day; others trade to 15:45.
- Lot size and freeze quantity come from the chain (30 and 601 in Dec 2026).
  Without a chain the lot size is unknown and `plan` asks for `--lot-size`.
- Zerodha does not take SL-M for options: the stop is SL with a limit a
  little beyond the trigger, which can miss in a fast fall. Say so.
- Options can lose the whole premium; buying keeps the loss to what you pay.
