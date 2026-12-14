#!/usr/bin/env python3
"""entry: watch one NSE setup bar by bar and say the moment to get in.

  python entry.py check RELIANCE                         # ORB long, 15-min range
  python entry.py check RELIANCE --side short            # breakdown below the range
  python entry.py check "NIFTY BANK" --side both         # whichever side breaks first (CE up, PE down)
  python entry.py check SBIN --setup level --level 1150  # first close above 1150
  python entry.py check RELIANCE --refresh               # fetch today's bars first
  python entry.py watch RELIANCE --every 60              # loop until triggered

States: not_open, waiting, triggered, expired. Writes trader/entry.json for
nse-exit. Never places an order.
"""

import argparse
import datetime as dt
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402


def evaluate(bars_all, symbol, now, setup="orb", side="long", or_minutes=15, level=None,
             volume_mult=0.0, window=("09:30", "14:30")):
    sgn = nc.side_sign(side)
    day = now.date()
    res = {"symbol": symbol, "side": side, "setup": setup, "date": day.isoformat(),
           "checked_at": now.strftime("%H:%M"), "or_minutes": or_minutes, "level": level}
    if not nc.is_trading_day(day):
        res.update(state="not_open", why="%s is a %s" % (day, nc.holiday_name(day) or "weekend"))
        return res
    if now < nc.at(day, nc.MARKET_OPEN):
        res.update(state="not_open", why="market opens 09:15")
        return res
    today = nc.by_session(bars_all).get(day, [])
    if not today:
        res.update(state="waiting", why="no bars for today yet; refresh the data")
        return res
    step = nc.bar_minutes(today)
    done = [b for b in today if nc.bar_end(b, step) <= now]
    res["interval_min"] = step
    res["last_bar"] = done[-1].t.strftime("%H:%M") if done else None
    orr = nc.opening_range(done, or_minutes)
    if orr:
        res["or_high"], res["or_low"] = orr[0], orr[1]
        res["or_end"] = orr[2].strftime("%H:%M")
    if setup == "orb":
        if not orr:
            res.update(state="waiting", why="opening range forming until %s" % (
                (nc.at(day, nc.MARKET_OPEN) + dt.timedelta(minutes=or_minutes)).strftime("%H:%M")))
            return res
        trigger_level = orr[0] if sgn > 0 else orr[1]
        start = orr[2]
    else:
        if level is None:
            raise SystemExit("error: --setup level needs --level")
        trigger_level = float(level)
        start = nc.at(day, nc.MARKET_OPEN)
    res["trigger_level"] = trigger_level
    w_open, w_close = (nc.at(day, nc.parse_hhmm(x)) for x in window)
    ref_vol = None
    if volume_mult:
        first = [b.v for b in done if b.t < start] or [b.v for b in done[:3]]
        ref_vol = sum(first) / len(first) if first else None
    for b in done:
        if b.t < start:
            continue
        end = nc.bar_end(b, step)
        crossed = b.c > trigger_level if sgn > 0 else b.c < trigger_level
        if not crossed:
            continue
        if ref_vol and b.v < volume_mult * ref_vol:
            continue
        if end < w_open:
            res.update(state="waiting", why="crossed at %s, before the entry window opens %s; "
                       "wait for a close beyond the level inside the window" % (end.strftime("%H:%M"), window[0]))
            continue
        if end > w_close:
            break
        res.update(state="triggered", trigger_time=end.strftime("%H:%M"), entry_price=b.c,
                   why="first %d-min close %s %.2f" % (step, "above" if sgn > 0 else "below", trigger_level),
                   bar={"t": b.t.strftime("%H:%M"), "o": b.o, "h": b.h, "l": b.l, "c": b.c, "v": b.v})
        return res
    if now > w_close:
        res.update(state="expired", why="no trigger inside the entry window %s-%s" % window)
        return res
    if done:
        last = done[-1].c
        res["last"] = last
        dist = (trigger_level - last) * sgn
        res.update(state="waiting", distance=round(dist, 2),
                   why="last close %.2f, needs a close %s %.2f (%.2f%% away)" % (
                       last, "above" if sgn > 0 else "below", trigger_level, abs(dist) / last * 100))
    else:
        res.update(state="waiting", why="no completed bar yet")
    return res


def evaluate_both(bars_all, symbol, now, **kw):
    """Check the long and the short side; the side whose trigger bar came
    first wins. With neither triggered, report the side the price is
    closer to (its distance says how far the other side is too)."""
    lo = evaluate(bars_all, symbol, now, side="long", **kw)
    sh = evaluate(bars_all, symbol, now, side="short", **kw)
    fired = [r for r in (lo, sh) if r["state"] == "triggered"]
    if fired:
        best = min(fired, key=lambda r: r["trigger_time"])
        best["checked_sides"] = "both"
        return best
    if lo["state"] == sh["state"] == "waiting" and "distance" in lo and "distance" in sh:
        best = lo if lo["distance"] <= sh["distance"] else sh
        other = sh if best is lo else lo
        best["why"] += "; the %s side needs %.2f more" % (other["side"], other["distance"])
    else:
        best = lo
    best["checked_sides"] = "both"
    return best


def run_check(a, cfg):
    now = nc.now_ist(a.now)
    if a.refresh:
        bars, src = nc.fetch_candles(a.symbol, a.interval, 5, a.source)
        nc.save_candles(a.symbol, a.interval, bars, src)
    bars = nc.load_candles(a.symbol, a.interval)
    kw = dict(setup=a.setup, or_minutes=a.or_minutes, level=a.level, volume_mult=a.volume_mult,
              window=tuple(cfg["entry_window"]))
    if a.side == "both":
        res = evaluate_both(bars, a.symbol, now, **kw)
    else:
        res = evaluate(bars, a.symbol, now, side=a.side, **kw)
    line = "%s %s %s: %s" % (res["checked_at"], a.symbol, res["side"] if a.side != "both" or
                             res["state"] == "triggered" else "both sides", res["state"].upper())
    if res["state"] == "triggered":
        line += " at %s, close %.2f" % (res["trigger_time"], res["entry_price"])
    print(line)
    print("  " + res.get("why", ""))
    if res.get("or_high"):
        print("  opening range %.2f - %.2f (ends %s)" % (res["or_high"], res["or_low"], res["or_end"]))
    nc.save_json(nc.tpath("entry.json"), res)
    return res


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("check", "watch"):
        s = sub.add_parser(name)
        s.add_argument("symbol", type=str.upper)
        s.add_argument("--setup", default="orb", choices=["orb", "level"])
        s.add_argument("--level", type=float)
        s.add_argument("--side", default="long", choices=["long", "short", "both"],
                       help="both: whichever side breaks first (for Bank Nifty: up = CE, down = PE)")
        s.add_argument("--or-minutes", type=int)
        s.add_argument("--interval", default="5minute")
        s.add_argument("--volume-mult", type=float, default=0.0,
                       help="trigger bar volume must be >= this x the opening-range bar average")
        s.add_argument("--refresh", action="store_true", help="fetch today's bars (kite/yahoo) first")
        s.add_argument("--source", choices=["auto", "kite", "yahoo"])
        if name == "watch":
            s.add_argument("--every", type=int, default=60, help="seconds between checks")
            s.add_argument("--max-checks", type=int, default=120)
    a = p.parse_args(argv)
    cfg = nc.load_config()
    a.or_minutes = a.or_minutes or cfg["or_minutes"]
    if a.side == "short" and not cfg["allow_short"]:
        raise SystemExit("error: shorts are off (allow_short: false in trader/config.json)")
    if a.side == "both" and not cfg["allow_short"] and a.symbol not in ("NIFTY BANK", "BANKNIFTY"):
        a.side = "long"  # a stock short needs allow_short; an index short only picks a PE
    if a.cmd == "check":
        run_check(a, cfg)
        return
    a.refresh = True
    for _ in range(a.max_checks):
        res = run_check(a, cfg)
        if res["state"] in ("triggered", "expired"):
            return
        time.sleep(a.every)


if __name__ == "__main__":
    main()
