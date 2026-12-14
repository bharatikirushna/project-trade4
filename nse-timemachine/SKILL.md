---
name: nse-timemachine
description: >-
  NSE Time Machine. Replays a planned trade before you risk a rupee: rebuilds
  the rest of the session 10,000 times from the stock's own 5-minute bars at
  the same time of day over the last ~60 sessions, and re-runs the same ORB
  rule (same stop method, same R multiple, same flat-by time) on every past
  session. Reports target first, stop first or still open, the average R,
  the average R after Zerodha charges, and a verdict against your bar
  (+0.15R after costs by default). Use when the user says "run the time
  machine", "replay this trade", "what are the odds", "backtest this setup",
  "is this a coin flip", "simulate", or after nse-exit writes a plan.
argument-hint: "[--sims N] [--seed N] [--plan path]"
---

# nse-timemachine

```bash
python3 "${CLAUDE_SKILL_DIR}/../nse-data/kitedata.py" fetch RELIANCE --interval 5minute --days 90   # if missing
python3 "${CLAUDE_SKILL_DIR}/timemachine.py" run
python3 "${CLAUDE_SKILL_DIR}/timemachine.py" run --sims 20000 --seed 7 --write
python3 "${CLAUDE_SKILL_DIR}/timemachine.py" run --plan trader/plan_index.json        # Bank Nifty replay
```

## Method, said plainly

- **Monte Carlo**: from the entry bar to the flat-by time, each 5-minute bar
  is drawn at random from that stock's bars at the same clock time in past
  sessions, applied as a move relative to the bar before. Seeded (19), so
  anyone can repeat it.
- **History**: the same rule on every past session in the file. Only ORB
  plans have a history; manual and option plans get the Monte Carlo only.
- A bar touching both stop and target counts as the stop. A bar opening
  through the stop fills at its open (worse than -1R).
- Charges are converted to R at the size nse-budget would take.

## The verdict

`min_expectancy_r` in `trader/config.json` (default 0.15) is the bar. The
verdict says CLEARS only when the Monte Carlo and a history of 10+ trades
both clear it after charges. Report the numbers, the verdict, and the
caveat: results days, F&O bans, block deals and news can do what 60
sessions never did. A simulation is a reality check, not a forecast.

Then `/nse-budget` if the user still wants the trade.
