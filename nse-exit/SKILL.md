---
name: nse-exit
description: >-
  NSE Exit Planner. Sets the stop and the target before you enter. Reads the
  trigger from nse-entry (or a price you give), puts the stop at the
  opening-range midpoint by default (or the far side of the range, a price,
  a percent, or a multiple of the 14-day ATR), rounds to the NSE tick (0.01
  under Rs 250, 0.05 to Rs 1,000, 0.10 to Rs 5,000...), sets the target at 2R
  (or any R, or a price), estimates Zerodha charges in R, and checks today's
  circuit band. Refuses stops on the wrong side or too tight. Writes
  trader/plan.json. Use when the user says "where's my stop", "set stop and
  target", "plan the exit", "what's my R", "risk reward", or right after
  nse-entry triggers.
argument-hint: "[--stop or-mid|or-far|price:X|pct:X|atr:K] [--target 2R|price:X]"
---

# nse-exit

```bash
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan                                   # look first
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --write                           # -> trader/plan.json
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --stop or-far --target 1.5R --write
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --stop atr:0.3 --write            # needs daily candles
python3 "${CLAUDE_SKILL_DIR}/exit.py" plan --symbol SBIN --side long --entry 1132 --stop price:1124 --target 2R --write
```

## How it rounds and refuses

- Stops round away from the entry to the tick, targets toward it. Pass
  `--tick` with Kite's `tick_size` if the instrument differs.
- Refuses: stop on the wrong side, target on the wrong side.
- Will not `--write` when the stop is under 3 ticks or 0.1% away, or when
  charges are over 0.25R at the size the budget would take. Say why and
  offer a wider stop or skipping the trade.
- Warns when the stop or target is outside today's circuit band (from
  `trader/prices.json`).
- `flat_by` (15:15 by default) is the time to be out, well before Zerodha's
  15:25 MIS square-off.

Show the plan in one line (entry, stop, target, R), then go to
`/nse-timemachine` before sizing.
