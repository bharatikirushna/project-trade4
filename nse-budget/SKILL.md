---
name: nse-budget
description: >-
  NSE Budget Manager. Sizes an intraday NSE trade in rupees: the whole shares
  whose loss at the stop, Zerodha charges included, fits your max loss per
  trade, inside your position cap and free cash after a buffer, with MIS
  margin at Zerodha's 5x. Says which limit decided. Writes trader/orders.json
  in the exact field names of the Zerodha Kite MCP orders tool: a LIMIT
  entry, an SL-M stop to place after the fill, and a target to place when
  alerts ring (Zerodha has no OCO for MIS). Refuses rather than shrinking the
  stop. Use when the user says "how many shares", "size this trade", "I have
  1 lakh", "risk 500 a trade", "set my rules", or after nse-exit/nse-timemachine.
argument-hint: "[--capital RUPEES] [--max-loss RUPEES]"
---

# nse-budget

```bash
python3 "${CLAUDE_SKILL_DIR}/size.py"                         # look first
python3 "${CLAUDE_SKILL_DIR}/size.py" --write                 # -> trader/orders.json
python3 "${CLAUDE_SKILL_DIR}/size.py" --capital 100000 --max-loss 500 --write
python3 "${CLAUDE_SKILL_DIR}/size.py" --live-price 1284.5 --write
```

## Your rules: trader/config.json

Copy `config.example.json` from this folder to `trader/config.json` and
edit. Rupees throughout. Key fields: `capital`, `max_loss_per_trade`,
`daily_loss_limit`, `max_trades_per_day`, `min_reward_risk`,
`cash_buffer_pct`, `max_position_pct`, `mis_leverage` (5), `entry_window`,
`flat_by`, `allow_short`, `allow_options`, `paper` (true), and an `options`
block for Bank Nifty. When the user states a rule ("I only risk 500"),
offer to write it into the config.

## The three legs

1. **entry**: LIMIT, 2 ticks through the trigger so it fills on a breakout.
2. **stop**: SL-M at the stop, placed right after the entry fills.
3. **target**: LIMIT at the target, placed only when nse-alerts rings it,
   after cancelling the stop order. Never rest both at once: with no OCO,
   both could fill and leave you short (or long) by surprise.

If `trader/prices.json` has a fresher price, sizing uses the worse of it and
the plan's entry. Next: `/nse-risk`, always.
