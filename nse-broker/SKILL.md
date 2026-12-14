---
name: nse-broker
description: >-
  NSE Order Executor for Zerodha through the Kite MCP connector. Paper by
  default. Shows each order as a plain ticket (rupee loss at the stop, gain at
  the target, flat-by time), takes the user's typed yes word for word, then
  hands Claude the exact arguments for the Zerodha MCP `orders` tool
  (mode=place); Kite then asks the user to approve in its own form or link.
  Records results and fills, builds the exit ticket to flatten a position,
  and keeps the day's log and net P&L after charges. Use when the user says
  "place the order", "buy it", "execute", "send to Zerodha", "close my
  position", "flatten", "get me out", "what's my P&L", or after nse-risk passes.
argument-hint: "[show | approve N | flatten SYMBOL | pnl]"
---

# nse-broker

The only skill here that can lead to a real order, so it is the strictest.
An order reaches NSE only after **four** gates, every time:

1. nse-risk passed this exact order today (fingerprint match);
2. the user typed a plain yes for this one order in the chat;
3. `"paper": false` is set in `trader/config.json` (paper is the default);
4. Kite's own approval: the Zerodha MCP shows a form or a browser link and
   the user confirms there. Claude never opens or approves that link.

```bash
python3 "${CLAUDE_SKILL_DIR}/ticket.py" show
python3 "${CLAUDE_SKILL_DIR}/ticket.py" approve --index 1 --reply "<the user's exact words>"
python3 "${CLAUDE_SKILL_DIR}/ticket.py" result --index 1 --status placed --order-id ID
python3 "${CLAUDE_SKILL_DIR}/ticket.py" fill --symbol RELIANCE --side BUY --qty 68 --price 1283.40
python3 "${CLAUDE_SKILL_DIR}/ticket.py" flatten --symbol RELIANCE
python3 "${CLAUDE_SKILL_DIR}/ticket.py" log
python3 "${CLAUDE_SKILL_DIR}/ticket.py" pnl
```

## The go-live gate

With `"paper": false`, `approve` refuses an entry until the closed paper
trades in trader/portfolio.json number at least `live_gate_min_trades` (20)
and average at least `live_gate_min_r` (0R) after charges. `ticket.py stats`
shows the record: trades, win rate, average and total after charges,
profit factor, worst losing streak, max drawdown. Do not offer to lower the
gate; it is the user's own rule, and only they edit the config.

## Steps: the entry

1. `show`. Present only READY tickets, in the script's plain words. A
   BLOCKED or NOT CHECKED ticket goes back to `/nse-risk`.
2. Ask: "Place order 1 exactly as shown? Reply yes to send it." Ask about one
   order at a time.
3. Pass the user's reply verbatim to `approve`. Anything but a plain yes
   ("yes but 50 shares", "ok maybe") is not approval: the script refuses and
   logs it. A changed order needs a new size, a new risk check and a new yes.
4. Paper mode: record the paper fill with `fill --paper` at the price the
   user would realistically have got.
5. Live mode: call the Zerodha MCP `orders` tool with exactly the printed
   arguments. If it returns `approval_required`, share the `approval_url`
   as a link and wait; then check with `mode=approval_status`. Never repeat a
   place call to retry. Record the outcome with `result`, and the fill.
6. Right after the entry fills, the stop leg (order 2) goes through the same
   steps: risk, show, yes, place.

## Steps: getting out

- Target rang: cancel the open stop order (Zerodha MCP `orders` mode=cancel,
  with the user's yes), then `flatten` and send it.
- Flat-by time: `flatten` every open MIS position. Zerodha squares off at
  15:25 (equity) / 15:26 (F&O) and charges Rs 50 + GST per order.
- `flatten` writes a MARKET exit with market protection; exits always pass
  the day limits in nse-risk.

## Never

- Never place, modify or cancel an order the user did not say yes to.
- Never batch orders, never retry a place call automatically.
- Never turn `paper` off on your own; the user edits that line.
- Kite API keys never go in the chat. GTTs and alerts set in Kite sit
  outside the MCP's order approval, so this skill does not create them.
