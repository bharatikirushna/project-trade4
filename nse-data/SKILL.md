---
name: nse-data
description: >-
  NSE market data for the NSE Day Trader pack. Gets 5-minute and daily candles
  and live quotes for NSE stocks and indices (NIFTY BANK, NIFTY 50) into
  trader/data, from Kite Connect REST (your API key), the Zerodha Kite MCP
  connector, or Yahoo's free .NS feed as a fallback. Shows market status
  (open, pre-open, holiday) in IST. Use when the user says "fetch data",
  "update candles", "get prices", "is the market open", "load RELIANCE",
  "refresh my data", "set up Kite data", or when another nse-* skill says
  candles are missing.
argument-hint: "[status | fetch SYMBOL | fetch-universe | quotes | import]"
---

# nse-data

Every other skill in this pack reads candles from `trader/data/` in one
format. This skill fills that folder. `${CLAUDE_SKILL_DIR}` is this skill's
folder. Use `python3`, or `python` on Windows if `python3` is not found.

```bash
python3 "${CLAUDE_SKILL_DIR}/kitedata.py" status                                   # market, keys, files
python3 "${CLAUDE_SKILL_DIR}/kitedata.py" fetch RELIANCE --interval 5minute --days 60
python3 "${CLAUDE_SKILL_DIR}/kitedata.py" fetch "NIFTY BANK" --interval 5minute --days 60
python3 "${CLAUDE_SKILL_DIR}/kitedata.py" fetch-universe --interval day --days 120 # before 9:15
python3 "${CLAUDE_SKILL_DIR}/kitedata.py" fetch-universe --interval 5minute --days 5  # after 9:30
python3 "${CLAUDE_SKILL_DIR}/kitedata.py" quotes RELIANCE SBIN                    # -> trader/prices.json
python3 "${CLAUDE_SKILL_DIR}/kitedata.py" import FILE --symbol RELIANCE --interval 5minute
python3 "${CLAUDE_SKILL_DIR}/kitedata.py" import-quotes FILE
python3 "${CLAUDE_SKILL_DIR}/kitedata.py" universe                                # F&O stock list
```

## Three sources, pick by job

| source | how | good for |
| --- | --- | --- |
| **Kite Connect REST** | `KITE_API_KEY` + `KITE_ACCESS_TOKEN` in the environment | everything, including the 219-stock scan and 60 days of bars |
| **Zerodha Kite MCP** | Claude calls `market` tools, saves the result, runs `import` | one stock or index at a time, quotes, option chains |
| **Yahoo (.NS)** | automatic when no Kite keys | a free fallback; delayed, unofficial, can rate-limit |

`--source auto` (the default) uses Kite REST when the keys are set, else
Yahoo. Keys live in environment variables only: never ask for them in the
chat, never print them. If the user pastes one, tell them to regenerate it
in the Kite developer console.

## The Kite MCP route (no API key needed)

1. Find the instrument token: `market` with `mode=search`,
   `search_mode=get_by_id`, `id="NSE:RELIANCE"` (index: `"NSE:NIFTY BANK"`, token 260105).
2. Candles: `market` with `mode=historical`, `instrument_token`, `interval`
   (`5minute`, `day`...), `from_date` and `to_date` in IST. Keep requests
   small: one session of 5-minute bars is 75 candles. For 60 days of history
   prefer Kite REST or Yahoo; a 60-day MCP result is too big to relay well.
3. Save the tool's JSON exactly as returned to `trader/mcp/<SYMBOL>_<interval>.json`
   (if Claude Code says the output was saved to a file, use that path), then
   `kitedata.py import <file> --symbol RELIANCE --interval 5minute`.
   Import merges with what is already there, so today's bars can be added
   to a 60-day Yahoo history.
4. Quotes: `market` `mode=quote` (OHLC, volume, circuit limits) for up to a
   few dozen symbols, save, `import-quotes`. Kite's `ohlc.close` is the
   previous session's close.

## Market facts this pack uses (from 7 Dec 2026)

- Regular session 09:15-15:30 IST, pre-open 09:00-09:08, closing auction
  15:30-15:40, index and stock F&O until 15:45 (expiring index contracts stop at 15:30).
- Zerodha auto square-off: equity MIS 15:25, F&O MIS 15:26, Rs 50 + GST per order.
- 2026 holidays are from NSE's circular. **2027 is tentative** until NSE
  publishes it: put the official dates in `trader/holidays.json` as
  `{"official_2027": true, "add": {"2027-01-26": "Republic Day"}, "remove": []}`.

## Rules

- Say which source the numbers came from. Yahoo is delayed: never present it as live.
- If a fetch fails for some symbols, report them and carry on with the rest.
- Do not fetch the whole universe through the MCP one call at a time; use
  Kite REST or Yahoo for that.
