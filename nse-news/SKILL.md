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
- nseindia.com's API often refuses scripts (HTTP 403). The script then
  uses NSE's own RSS feeds on nsearchives.nseindia.com instead (tagged
  "NSE RSS"): today's filings and recent board-meeting notices with their
  meeting dates. Older filings are not in those feeds; say so. If both fail,
  Claude can search the web for "<company> NSE announcement" and say that
  is where the item came from.
- Headlines are searched by company name ("HDFC Bank"), looked up once from
  Yahoo and kept in trader/data/names.json. Pass --name for a better one.
- Summarise per stock in a line or two. Do not paste article text; link it.
