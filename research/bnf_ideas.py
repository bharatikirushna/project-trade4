#!/usr/bin/env python3
"""Pre-registered Bank Nifty ideas, scored the same way as bnf_orb_yearly.py:
quarter by quarter, after Zerodha charges and slippage, plus a walk-forward
check (first half of the year vs second half). The list was fixed before
any results were seen; add ideas here, do not tune them on the results.

  python research/bnf_ideas.py            # reads trader/data/NIFTY_BANK_5minute.json (a year of 5-minute bars)

Ideas:
  base   15-min opening range, entries by 10:30, 15/30            (the original rule)
  or30   30-min opening range (09:15-09:45), entries by 11:30, 25/50
  or60   60-min opening range (09:15-10:15), entries by 12:30, 25/50
  noexp  base, skipping expiry week (the 7 days up to monthly expiry)
  nr7    base, only after an NR7 day (narrowest daily range of the last 7)
  hold   15-min range, 25-point stop, no target, out at 15:15
  or30nr 30-min range only after an NR7 day, 25/50

Option P&L is estimated from index moves at delta 0.5 with no time decay, so
longer holds look better here than they would trade.
"""

import argparse
import calendar
import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core"))
import nsecore as nc  # noqa: E402

IDEAS = {
    "base": dict(or_min=15, win="10:30", sl=15, tg=30),
    "or30": dict(or_min=30, win="11:30", sl=25, tg=50),
    "or60": dict(or_min=60, win="12:30", sl=25, tg=50),
    "noexp": dict(or_min=15, win="10:30", sl=15, tg=30, no_expiry_week=True),
    "nr7": dict(or_min=15, win="10:30", sl=15, tg=30, nr7=True),
    "hold": dict(or_min=15, win="10:30", sl=25, tg=None),
    "or30nr": dict(or_min=30, win="11:30", sl=25, tg=50, nr7=True),
}


def monthly_expiry(year, month):
    last = dt.date(year, month, calendar.monthrange(year, month)[1])
    d = last - dt.timedelta(days=(last.weekday() - 1) % 7)   # last Tuesday
    while not nc.is_trading_day(d):
        d -= dt.timedelta(days=1)
    return d


def in_expiry_week(d):
    e = monthly_expiry(d.year, d.month)
    if d > e:
        y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
        e = monthly_expiry(y, m)
    return 0 <= (e - d).days <= 6


def walk(bars, e, sgn, sl, tg, start, until):
    last = None
    stop = e - sgn * sl
    tgt = None if tg is None else e + sgn * tg
    for b in bars:
        if b.t < start:
            continue
        if b.t >= until:
            break
        last = b
        if sgn > 0:
            if b.o <= stop:
                return b.o
            if b.l <= stop:
                return stop
            if tgt is not None and b.h >= tgt:
                return max(tgt, b.o)
        else:
            if b.o >= stop:
                return b.o
            if b.h >= stop:
                return stop
            if tgt is not None and b.l <= tgt:
                return min(tgt, b.o)
    return last.c if last else e


def run(S, idea, a):
    days = list(S)
    rng = {d: max(b.h for b in S[d]) - min(b.l for b in S[d]) for d in days}
    out = []
    for i, d in enumerate(days):
        if i < 7:
            continue
        if idea.get("no_expiry_week") and in_expiry_week(d):
            continue
        if idea.get("nr7"):
            prev7 = [rng[x] for x in days[i - 7:i]]
            if rng[days[i - 1]] != min(prev7):
                continue
        bars = S[d]
        orr = nc.opening_range(bars, idea["or_min"])
        if not orr:
            continue
        hi, lo, end = orr
        trig = None
        for b in bars:
            if b.t < end:
                continue
            if b.t + dt.timedelta(minutes=5) > nc.at(d, nc.parse_hhmm(idea["win"])):
                break
            if b.c > hi:
                trig = (b, 1)
                break
            if b.c < lo:
                trig = (b, -1)
                break
        if not trig:
            continue
        b, sgn = trig
        e = b.c
        sl_i = idea["sl"] / a.delta
        tg_i = None if idea["tg"] is None else idea["tg"] / a.delta
        px = walk(bars, e, sgn, sl_i, tg_i, b.t + dt.timedelta(minutes=5), nc.at(d, dt.time(15, 15)))
        lots = max(1, int(a.max_loss // (idea["sl"] * a.lot + 160)))
        q = lots * a.lot
        pts = (px - e) * sgn * a.delta - 2 * a.slippage
        ch = nc.trade_charges("OPT", a.premium * q, (a.premium + pts) * q)["total"]
        out.append((d, (pts * q - ch) / (idea["sl"] * q)))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=os.path.join("trader", "data", "NIFTY_BANK_5minute.json"))
    p.add_argument("--slippage", type=float, default=2.0)
    p.add_argument("--delta", type=float, default=0.5)
    p.add_argument("--premium", type=float, default=800.0)
    p.add_argument("--lot", type=int, default=30)
    p.add_argument("--max-loss", type=float, default=1500.0)
    a = p.parse_args()
    S = nc.by_session(nc.parse_candles(nc.load_json(a.data)))
    days = list(S)
    half = days[len(days) // 2]
    qs = {}
    for d in days:
        qs.setdefault("%d-Q%d" % (d.year, (d.month - 1) // 3 + 1), set()).add(d)
    qs = {k: v for k, v in qs.items() if len(v) >= 15}
    print("%d sessions %s to %s; avg R per trade after charges and %.0f-pt slippage a side" % (
        len(days), days[0], days[-1], a.slippage))
    print("%-7s %6s %7s %8s %8s " % ("idea", "trades", "year", "1st half", "2nd half")
          + " ".join("%8s" % k for k in qs) + "  quarters>0")
    for name, idea in IDEAS.items():
        t = run(S, idea, a)
        if not t:
            print("%-7s  no trades" % name)
            continue
        h1 = [r for d, r in t if d < half]
        h2 = [r for d, r in t if d >= half]
        cells, pos = [], 0
        for k, ds in qs.items():
            r = [x for d, x in t if d in ds]
            avg = sum(r) / len(r) if r else None
            pos += bool(avg and avg > 0)
            cells.append("%+8.2f" % avg if avg is not None else "%8s" % "-")
        print("%-7s %6d %+7.2f %+8.2f %+8.2f " % (name, len(t), sum(r for _, r in t) / len(t),
                                                  sum(h1) / len(h1) if h1 else 0, sum(h2) / len(h2) if h2 else 0)
              + " ".join(cells) + "  %d of %d" % (pos, len(qs)))


if __name__ == "__main__":
    main()
