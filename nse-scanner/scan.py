#!/usr/bin/env python3
"""scan: find intraday setups across NSE F&O stocks.

  python scan.py daily                       # pre-market, from daily candles
  python scan.py orb --at 09:45              # opening-range breakouts so far today
  python scan.py orb --at 09:45 --side short # breakdowns instead
  python scan.py orb --at 10:00 --watchlist  # only the names from `daily`

Reads candles from trader/data (fill them with the nse-data skill:
`kitedata.py fetch-universe --interval day --days 120` before the open, and
`kitedata.py fetch-universe --interval 5minute --days 1` after it). Writes
trader/watchlist.json for nse-news and nse-entry.
"""

import argparse
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def universe(path=None):
    for p in [path, nc.tpath("universe.json"), os.path.join(HERE, "fno_universe.json")]:
        if p and os.path.exists(p):
            if p.endswith(".txt"):
                with open(p, encoding="utf-8-sig") as f:
                    return [s.strip().upper() for s in f if s.strip() and not s.startswith("#")]
            obj = nc.load_json(p)
            return list(obj["symbols"] if isinstance(obj, dict) else obj)
    raise SystemExit("error: no universe file")


# -------------------------------------------------------------- daily setups

def daily_setups(bars, min_turnover_cr):
    """Setups on the last completed daily bar. Returns None when the stock is
    too illiquid or the history too short."""
    if len(bars) < 30:
        return None
    c = [b.c for b in bars]
    h = [b.h for b in bars]
    l = [b.l for b in bars]
    turnover = sum(b.c * b.v for b in bars[-20:]) / 20 / 1e7
    if turnover < min_turnover_cr:
        return None
    last, prev = bars[-1], bars[-2]
    s20, s20p = nc.sma(c, 20), nc.sma(c[:-1], 20)
    r14, r14p = nc.rsi(c, 14), nc.rsi(c[:-1], 14)
    a14 = nc.atr(bars, 14)
    tags = []
    if last.c > max(c[-21:-1]):
        tags.append(("breakout_20d", "long"))
    if last.c < min(c[-21:-1]):
        tags.append(("breakdown_20d", "short"))
    pole = c[-4] / c[-9] - 1
    band = (max(h[-3:]) - min(l[-3:])) / last.c
    if pole >= 0.06 and band <= 0.04 and last.c >= c[-4] * 0.97:
        tags.append(("bull_flag", "long"))
    if pole <= -0.06 and band <= 0.04 and last.c <= c[-4] * 1.03:
        tags.append(("bear_flag", "short"))
    if prev.c < s20p and last.c > s20:
        tags.append(("reclaimed_20dma", "long"))
    if prev.c > s20p and last.c < s20:
        tags.append(("lost_20dma", "short"))
    if r14 is not None and r14 < 30:
        tags.append(("oversold", "long"))
    if r14p is not None and r14p < 30 and last.c > prev.h:
        tags.append(("oversold_bounce", "long"))
    if r14 is not None and r14 > 75:
        tags.append(("overbought", "short"))
    return {"close": last.c, "date": last.t.date().isoformat(), "turnover_cr": round(turnover, 1),
            "rsi14": None if r14 is None else round(r14, 1), "atr_pct": None if a14 is None else round(a14 / last.c * 100, 2),
            "chg_pct": round((last.c / prev.c - 1) * 100, 2), "setups": [t for t, _ in tags],
            "sides": sorted({s for _, s in tags})}


def cmd_daily(a):
    cfg = nc.load_config()
    syms = universe(a.universe)
    rows, missing = [], 0
    for s in syms:
        bars = nc.load_candles(s, "day", required=False)
        if not bars:
            missing += 1
            continue
        r = daily_setups(bars, a.min_turnover if a.min_turnover is not None else cfg["min_turnover_cr"])
        if r and r["setups"] and (a.side == "both" or a.side in r["sides"]):
            r["symbol"] = s
            rows.append(r)
    if missing == len(syms):
        raise SystemExit("error: no daily candles in trader/data. Run first:\n"
                         "  python <nse-data>/kitedata.py fetch-universe --interval day --days 120")
    rows.sort(key=lambda r: (-len(r["setups"]), -r["turnover_cr"]))
    rows = rows[:a.top]
    last_dates = sorted({r["date"] for r in rows})
    print("daily scan: %d stocks, %d with setups (top %d shown), %d without data" % (
        len(syms) - missing, len(rows), a.top, missing))
    if last_dates:
        print("last daily bar: %s" % ", ".join(last_dates))
    print("%-12s %9s %7s %6s %6s %8s  %s" % ("symbol", "close", "chg%", "rsi", "atr%", "turn.cr", "setups"))
    for r in rows:
        print("%-12s %9.2f %+7.2f %6s %6s %8.1f  %s" % (r["symbol"], r["close"], r["chg_pct"], r["rsi14"],
                                                        r["atr_pct"], r["turnover_cr"], ", ".join(r["setups"])))
    out = {"kind": "daily", "made_at": nc.now_ist(a.now).isoformat(timespec="seconds"), "items": rows}
    nc.save_json(nc.tpath("watchlist.json"), out)
    print("-> %s" % nc.tpath("watchlist.json"))


# ---------------------------------------------------------------- ORB scan

def orb_one(bars_all, day, at_dt, minutes, side):
    sessions = nc.by_session(bars_all)
    today = sessions.get(day)
    if not today:
        return None, "no bars for %s" % day
    step = nc.bar_minutes(today)
    done = [b for b in today if nc.bar_end(b, step) <= at_dt]
    orr = nc.opening_range(done, minutes)
    if not orr:
        return None, "opening range not complete"
    hi, lo, end = orr
    sgn = nc.side_sign(side)
    trig = None
    for b in done:
        if b.t < end:
            continue
        if (sgn > 0 and b.c > hi) or (sgn < 0 and b.c < lo):
            trig = b
            break
    or_vol = sum(b.v for b in done if b.t < end)
    past = [sum(b.v for b in bars if b.t < nc.at(d, nc.MARKET_OPEN) + dt.timedelta(minutes=minutes))
            for d, bars in sessions.items() if d < day][-20:]
    rvol = (or_vol / (sum(past) / len(past))) if past and sum(past) else None
    last = done[-1]
    level = hi if sgn > 0 else lo
    return {"or_high": hi, "or_low": lo, "or_range_pct": round((hi - lo) / lo * 100, 2),
            "triggered": bool(trig), "trigger_time": nc.bar_end(trig, step).strftime("%H:%M") if trig else None,
            "trigger_close": trig.c if trig else None, "last": last.c, "last_bar": last.t.strftime("%H:%M"),
            "beyond_pct": round((last.c - level) / level * 100 * sgn, 2),
            "rvol": None if rvol is None else round(rvol, 2)}, None


def cmd_orb(a):
    now = nc.now_ist(a.now)
    day = dt.date.fromisoformat(a.date) if a.date else now.date()
    if not nc.is_trading_day(day):
        raise SystemExit("%s is not a trading day (%s)" % (day, nc.holiday_name(day) or "weekend"))
    at_dt = nc.at(day, nc.parse_hhmm(a.at)) if a.at else now
    syms = universe(a.universe)
    if a.watchlist:
        wl = nc.load_json(nc.tpath("watchlist.json"), {}) or {}
        syms = [i["symbol"] for i in wl.get("items", [])] or syms
    hits, skipped, wide = [], 0, 0
    for s in syms:
        bars = nc.load_candles(s, a.interval, required=False)
        if not bars:
            skipped += 1
            continue
        r, why = orb_one(bars, day, at_dt, a.minutes, a.side)
        if not r:
            skipped += 1
            continue
        if r["or_range_pct"] > a.max_range:
            wide += 1
            continue
        if r["triggered"]:
            r["symbol"] = s
            r["side"] = a.side
            hits.append(r)
    if skipped == len(syms):
        raise SystemExit("error: no %s bars for %s. After 9:30, run:\n  python <nse-data>/kitedata.py "
                         "fetch-universe --interval %s --days 5" % (a.interval, day, a.interval))
    hits.sort(key=lambda r: (-(r["rvol"] or 0), -r["beyond_pct"]))
    word = "above the high" if a.side == "long" else "below the low"
    print("ORB scan %s at %s: %d of %d stocks closed a bar %s of their %d-min opening range "
          "(%d skipped: no data or range unfinished, %d ranges wider than %.1f%%)" % (
              day, at_dt.strftime("%H:%M"), len(hits), len(syms) - skipped, word, a.minutes, skipped, wide, a.max_range))
    print("%-12s %9s %9s %6s %6s %9s %7s %6s" % ("symbol", "or_high", "or_low", "rng%", "trig", "trig_px", "now%", "rvol"))
    for r in hits[:a.top]:
        print("%-12s %9.2f %9.2f %6.2f %6s %9.2f %+7.2f %6s" % (
            r["symbol"], r["or_high"], r["or_low"], r["or_range_pct"], r["trigger_time"], r["trigger_close"],
            r["beyond_pct"], r["rvol"]))
    out = {"kind": "orb", "date": day.isoformat(), "at": at_dt.strftime("%H:%M"), "side": a.side,
           "or_minutes": a.minutes, "made_at": now.isoformat(timespec="seconds"), "items": hits[:a.top]}
    nc.save_json(nc.tpath("watchlist.json"), out)
    print("-> %s" % nc.tpath("watchlist.json"))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now")
    p.add_argument("--universe")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("daily")
    s.add_argument("--top", type=int, default=30)
    s.add_argument("--min-turnover", type=float, help="Rs crore a day (default from config, 25)")
    s.add_argument("--side", default="both", choices=["both", "long", "short"])
    s.set_defaults(fn=cmd_daily)
    s = sub.add_parser("orb")
    s.add_argument("--at", help="HH:MM IST; default now")
    s.add_argument("--date", help="YYYY-MM-DD; default today")
    s.add_argument("--minutes", type=int, default=15)
    s.add_argument("--interval", default="5minute")
    s.add_argument("--side", default="long", choices=["long", "short"])
    s.add_argument("--max-range", type=float, default=3.0, help="skip opening ranges wider than this %%")
    s.add_argument("--watchlist", action="store_true", help="only scan names in trader/watchlist.json")
    s.add_argument("--top", type=int, default=25)
    s.set_defaults(fn=cmd_orb)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
