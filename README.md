# NSE Day Trader skill

11 Claude skills for intraday trading on the **National Stock Exchange of
India** with **Zerodha**: scan the F&O stocks, read the filings, time the
entry, set the exit, replay the trade 10,000 times, size it in rupees with
Zerodha's real charges, check it against your rules, and send it through the
**Kite MCP** only after you say yes. Bank Nifty options included.

Paper trading is the default. Nothing in this pack can place an order on its
own.

Adapted from [The Day Trader skill](https://github.com/Jakeschincariol/day-trader-skill)
(MIT), rebuilt for NSE hours, holidays, ticks, MIS, Zerodha charges and Kite.

## Install (Windows PowerShell)

```powershell
git clone https://github.com/bharatikirushna/project-trade4.git
New-Item -ItemType Directory -Force "$HOME\.claude\skills" | Out-Null
Copy-Item -Recurse -Force project-trade4\nse-* "$HOME\.claude\skills\"
```

Mac / Linux: `cp -r project-trade4/nse-* ~/.claude/skills/`.
Or as a Claude Code plugin:

```
/plugin marketplace add bharatikirushna/project-trade4
/plugin install nse-day-trader-skill@nse-day-trader-skill
```

Python 3.8+, standard library only, nothing to pip install. On Windows the
skills use `python3` and fall back to `python`.

## The eleven

| command | job |
| --- | --- |
| `/nse-data` | Candles and quotes into `trader/data`: Kite Connect REST, the Kite MCP, or Yahoo `.NS` as a free fallback. Market status. |
| `/nse-scanner` | 219 F&O stocks: pre-market daily setups, then opening-range breakouts (long or short) with relative volume. |
| `/nse-news` | NSE announcements, results dates, Google News India, the F&O ban list. New items only, tagged. |
| `/nse-entry` | Bar by bar: waiting, triggered, expired. First 5-minute close beyond the opening range. |
| `/nse-exit` | Stop (OR midpoint, far side, %, ATR) and target (R or price), tick-rounded, with charges in R. |
| `/nse-timemachine` | 10,000 simulated sessions from the stock's own bars, plus every past day the rule fired, after charges. |
| `/nse-budget` | Shares that fit your rupee max loss with charges, MIS margin at 5x; writes Kite-shaped orders. |
| `/nse-risk` | PASS or BLOCK: window, square-off, max loss, daily limit, trades/day, margin, circuits, duplicates, lots. |
| `/nse-broker` | Plain tickets, your yes word for word, exact Zerodha MCP `orders` arguments, fills, flatten, P&L. |
| `/nse-alerts` | Stop, target, flat-by time, % moves, market open; rings once. |
| `/nse-banknifty` | ATM CE/PE from the Kite chain, premium-point stop/target, sizing in lots, options window. |

## One trade, end to end

```
nse-data -> nse-scanner -> nse-news -> nse-entry -> nse-exit -> nse-timemachine
        -> nse-budget -> nse-risk -> nse-broker          alerts while it is open
```

Everything lands in a `trader/` folder in the directory you run Claude from;
each skill reads what the last one wrote. Times are IST.

1. **9:00** `/nse-data` then `/nse-scanner daily`: setups from yesterday's close.
2. `/nse-news` on the shortlist: results today? board meeting? F&O ban?
3. **9:45** `/nse-scanner orb --at 09:45`: who closed above their 15-minute range.
4. `/nse-entry RELIANCE`: TRIGGERED at 9:40, close 1284.00.
5. `/nse-exit`: stop at the range midpoint, target 2R, flat by 15:15.
6. `/nse-timemachine`: target first x %, stop first y %, average R after charges, verdict against your +0.15R bar.
7. `/nse-budget`: shares whose loss at the stop *including charges* is under your max.
8. `/nse-risk`: PASS or BLOCK, with the reason.
9. `/nse-broker`: you type yes; Claude calls the Zerodha MCP; Kite asks you to approve.
10. `/nse-alerts add --from-plan`: rings on the stop, the target and 15:15.

## Data: three routes

| | setup | use it for |
| --- | --- | --- |
| **Kite Connect REST** | set `KITE_API_KEY` and `KITE_ACCESS_TOKEN` (the access token is new each day after you log in) | the whole-universe scan and 60-day histories, at full speed |
| **Kite MCP** (Zerodha connector in Claude) | nothing extra | single stocks, today's bars, quotes, option chains, and every order |
| **Yahoo `.NS`** | nothing | free fallback when no keys: delayed, unofficial |

The MCP's results are imported with `kitedata.py import`, so all three end
up in one file format.

## Your rules

Copy `nse-budget/config.example.json` to `trader/config.json`:

```json
{
  "capital": 100000, "max_loss_per_trade": 500, "daily_loss_limit": 1500,
  "max_trades_per_day": 3, "min_reward_risk": 1.5, "cash_buffer_pct": 10,
  "mis_leverage": 5, "entry_window": ["09:30", "14:30"], "flat_by": "15:15",
  "allow_short": true, "allow_options": true, "min_expectancy_r": 0.15, "paper": true,
  "options": {"window": ["09:15", "10:30"], "max_lots": 2, "sl_points": 15, "target_points": 30},
  "max_consecutive_losses": 2, "live_gate_min_trades": 20, "live_gate_min_r": 0.0
}
```

## Built in (checked December 2026)

- **Session** from 7 Dec 2026: cash 09:15-15:30, closing auction 15:30-15:40,
  F&O to 15:45. Zerodha MIS auto square-off 15:25 equity, 15:26 F&O (Rs 50 + GST per order).
- **Holidays**: NSE 2026 circular. 2027 is *tentative* until NSE publishes it;
  add the official dates to `trader/holidays.json`.
- **Ticks**: 0.01 under Rs 250, 0.05 to 1,000, 0.10 to 5,000, 0.50 to 10,000,
  1.00 to 20,000, 5.00 above; index futures by level; options 0.05.
- **Zerodha charges**: intraday 0.03% or Rs 20 per order, STT 0.025% sell,
  NSE 0.00307%, stamp 0.003% buy, SEBI Rs 10/crore, GST 18%. Options Rs 20 per
  order, STT 0.15% of sell premium (from 1 Apr 2026), NSE 0.03553%. Override
  any of them under `"charges"` in the config.
- **Bank Nifty**: monthly expiry (last Tuesday), lot size and freeze quantity
  read from Kite (30 and 601 in Dec 2026).

## What the research found (read this first)

On a full year of Kite data (247 sessions, Dec 2025 - Dec 2026), the Bank
Nifty opening-range breakout with ATM options lost money after charges and
2 points of slippage at every stop/target tested (10/10 to 50/150), following
or fading the breakout, with or without a 20-day trend filter. It made money
only in Oct-Dec 2026, a trending quarter. A setting picked on that quarter
alone (25/50) looked good and failed on the nine months before it. Six more
ideas, fixed before any results were seen (30- and 60-minute ranges, skipping
expiry week, NR7 days, holding to 15:15, 30-minute + NR7), also lost every
year-long test (`research/bnf_ideas.py`). The reason: before costs every
version is close to zero (+0.01R to +0.07R a trade), so the breakout carries
almost no information, while charges and slippage take 0.30R-0.44R a trade.
No setting fixes that; a profitable rule needs a much larger edge before
costs, or trades where costs are small next to the move. So the
pack now refuses live orders until your own paper record clears the bar
(`live_gate_*`), and `research/bnf_orb_yearly.py` scores any new idea quarter
by quarter with costs before you paper-trade it.

Swing trading (delivery, long only, held days to weeks) was tested next on
five years of daily bars for the 218 F&O stocks (`research/swing_ideas.py`,
Dec 2021 - Dec 2026, 0.45% costs a round trip). Against simply holding any
uptrending stock for 10 days (+0.47% a trade): the 20-day breakout averaged
+0.65% but lost money in 2024, 2025 and 2026, with all of its lead from the
2023 bull market; RSI(2) dips and bull flags did worse than drift. None is a
reliable edge, and every figure is flattered by using today's F&O list.
Taking breakouts only while the Nifty 50 is above its 200-day average raised
the average to +0.82% a trade but still lost in 2024, 2025 and 2026.

## Research

`research/bnf_orb_vectorbt.py` tests the Bank Nifty opening-range breakout
over a grid of stops and targets with [vectorbt](https://github.com/polakowo/vectorbt)
(`pip install vectorbt`; not needed by the skills). Run it from the folder
that holds `trader\`:

```powershell
python $HOME\project-trade4\research\bnf_orb_vectorbt.py
```

It reads `trader/data/NIFTY_BANK_5minute.json`, estimates option moves from
index moves at delta 0.5, charges Zerodha's fees per trade and ranks the
settings by average R, split into older and recent halves. A ranking, not a
promise: paper-trade the setting you pick.

## Tests

```bash
python -m unittest discover -s tests -v
```

62 offline tests on real Kite fixtures (RELIANCE candles and a Bank Nifty
chain captured on 14 Dec 2026) and synthetic sessions. After editing
`core/nsecore.py`, run `python tools/sync_core.py`: every skill carries its
own copy so it can be installed alone, and a test fails if any copy drifts.

## Fine print

**Not investment advice.** This is software that reads data and does
arithmetic. SEBI's own studies found that most individual intraday and F&O
traders lose money. You can lose money. Decide for yourself, and speak to a
SEBI-registered adviser if you need advice.

**No order without your yes.** Only `/nse-broker` leads to an order, only
after `/nse-risk` passes that exact order, you type yes, `paper` is off,
and you approve in Kite's own form. GTTs and Kite alerts sit outside the MCP's
order approval, so this pack never creates them.

**Stops are not guarantees.** An SL-M can fill past its trigger in a fast
market; an SL (used for options) can miss entirely. The loss shown is the
loss at the stop price.

**The Time Machine is a simulation, not a prediction**, built from about 60
sessions of the stock's own bars. Results, bans, block deals and news can do
what those sessions never did.

**Free data is unofficial.** Yahoo can lag or rate-limit; NSE's website can
refuse scripted requests. Check anything that matters in Kite before you act.

**Taxes.** Intraday equity profits are speculative business income; F&O is
non-speculative business income. Nothing here is tax advice.
