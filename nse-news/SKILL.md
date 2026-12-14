---
name: nse-news
description: >-
  NSE News Monitor. Before a setup becomes a trade, reads what could move
  the stock: NSE corporate announcements (results, board meetings, orders,
  deals, fund raising), the NSE event calendar (results dates this week),
  Google News India headlines, and the F&O ban list. Shows only what is new
  since the last check, newest first, in IST, tagged (results, dividend,
  deal, order_win, analyst, block_deal, regulatory, management, pledge,
  macro). Use when the user says "any news on RELIANCE", "why is this
  moving", "news on my watchlist", "morning briefing", "results this week",
  "F&O ban list", "did anything break", or after nse-scanner finds setups.
argument-hint: "[--tickers ...] [ban]"
---

# nse-news

```bash
python3 "${CLAUDE_SKILL_DIR}/news.py"                               # the watchlist from nse-scanner
python3 "${CLAUDE_SKILL_DIR}/news.py" --tickers RELIANCE SBIN --hours 18
python3 "${CLAUDE_SKILL_DIR}/news.py" --tickers TATAMOTORS --name "Tata Motors"
python3 "${CLAUDE_SKILL_DIR}/news.py" ban                           # -> trader/fo_ban.json
python3 "${CLAUDE_SKILL_DIR}/news.py" --all                         # include items shown before
```

## Reading it

- A results date today or tomorrow, a board meeting, or an F&O ban is the
  headline: say it first. A day trade is out before the close, but results
  in market hours, or a stock gapping on news, change the odds.
- nseindia.com sometimes refuses scripted requests. The script warms a
  session like a browser and reports any feed that failed; the others still
  run. If NSE fails, Claude can search the web for "<company> NSE
  announcement today" and say that is where the item came from.
- Summarise per stock in a line or two. Do not paste article text; link it.
