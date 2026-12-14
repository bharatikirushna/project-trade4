---
name: nse-scanner
description: >-
  NSE Chart Scanner. Scans the ~219 NSE F&O stocks (liquid enough for
  intraday) for setups: a pre-market scan on daily candles (20-day closing
  high breakout or breakdown, bull and bear flags, reclaimed or lost 20-day
  average, oversold, oversold bounce, overbought, with turnover, RSI and ATR%)
  and an intraday opening-range breakout scan on 5-minute bars with relative
  volume. Writes trader/watchlist.json for nse-news and nse-entry. Use when
  the user says "scan the market", "find setups", "what is breaking out",
  "ORB scan", "opening range breakouts on NSE", "pre-market scan", "build my
  watchlist", "stocks for intraday today", or at the start of a trading day.
argument-hint: "[daily | orb] [--at HH:MM] [--side long|short]"
---

# nse-scanner

The first step of a day trade on NSE. Times are IST. `${CLAUDE_SKILL_DIR}`
is this skill's folder; nse-data sits next to it.

```bash
# before 9:15: daily candles for the universe, then the daily scan
python3 "${CLAUDE_SKILL_DIR}/../nse-data/kitedata.py" fetch-universe --interval day --days 120
python3 "${CLAUDE_SKILL_DIR}/scan.py" daily
python3 "${CLAUDE_SKILL_DIR}/scan.py" daily --side short --top 20

# after the opening range (9:30 for 15 minutes): today's 5-minute bars, then ORB
python3 "${CLAUDE_SKILL_DIR}/../nse-data/kitedata.py" fetch-universe --interval 5minute --days 5
python3 "${CLAUDE_SKILL_DIR}/scan.py" orb --at 09:45
python3 "${CLAUDE_SKILL_DIR}/scan.py" orb --at 09:45 --side short
python3 "${CLAUDE_SKILL_DIR}/scan.py" orb --at 10:00 --watchlist      # only the daily scan's names
```

## The universe

The NSE F&O stock list (219 names, Dec 2026 series, from Kite's instrument
master) ships as `fno_universe.json`. Refresh it with
`kitedata.py universe` (Kite keys) or give your own list with
`--universe my_list.txt` (one symbol per line). Indices are not in it.

## What it reports

- **daily**: each stock with at least one setup, ranked by how many setups
  and turnover; stocks under `min_turnover_cr` (Rs 25 crore a day by
  default) are skipped.
- **orb**: stocks whose first completed 5-minute bar after the opening range
  CLOSED beyond it by `--at`, ranked by relative volume (the opening range's
  volume against its average over the last 20 sessions). Ranges wider than
  3% are skipped as too wide to stop out sensibly (`--max-range`).

## Hand-off

Show the table, name the two or three strongest with one line each, then
suggest `/nse-news` on them before anything else. A scan is a list of
candidates, not a recommendation to trade. Not financial advice.
