#!/usr/bin/env python3
"""Score a Bank Nifty opening-range idea quarter by quarter, after charges
and slippage, so one lucky stretch cannot pass for an edge.

  python research/bnf_orb_yearly.py                          # 15/30 and 25/50, follow the break
  python research/bnf_orb_yearly.py --rules 15/30,25/50,40/80 --trend
  python research/bnf_orb_yearly.py --fade --slippage 3

Reads trader/data/NIFTY_BANK_5minute.json (a year of 5-minute bars: Kite
Connect, or Kite MCP results imported with nse-data; Yahoo only keeps 60
days). Rule: 15-minute opening range, first 5-minute close beyond it by
--window-end, ATM option (index move x delta), out by --flat-by. --trend
keeps only breaks on the side of the 20-day average; --fade buys the
opposite option. Slippage is premium points lost on each side.

A rule is worth paper-trading only if it is positive in most quarters here,
not just on average.
"""

import argparse
import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core"))
import nsecore as nc  # noqa: E402


def walk(bars, e, sgn, sl, tg, start, until):
    last = None
    stop, tgt = e - sgn * sl, e + sgn * tg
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
            if b.h >= tgt:
                return max(tgt, b.o)
        else:
            if b.o >= stop:
                return b.o
            if b.h >= stop:
                return stop
            if b.l <= tgt:
                return min(tgt, b.o)
    return last.c if last else e


def trades(S, rule, a):
    sl_p, tg_p = rule
    days = list(S)
    closes = [S[d][-1].c for d in days]
    out = []
    for i, d in enumerate(days):
        if a.trend and i < 20:
            continue
        bars = S[d]
        orr = nc.opening_range(bars, a.or_minutes)
        if not orr:
            continue
        hi, lo, end = orr
        trig = None
        for b in bars:
            if b.t < end:
                continue
            if b.t + dt.timedelta(minutes=5) > nc.at(d, nc.parse_hhmm(a.window_end)):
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
        if a.trend and (b.c - sum(closes[i - 20:i]) / 20) * sgn <= 0:
            continue
        if a.fade:
            sgn = -sgn
        e = b.c
        px = walk(bars, e, sgn, sl_p / a.delta, tg_p / a.delta, b.t + dt.timedelta(minutes=5),
                  nc.at(d, nc.parse_hhmm(a.flat_by)))
        lots = max(1, int(a.max_loss // (sl_p * a.lot + 160)))
        q = lots * a.lot
        pts = (px - e) * sgn * a.delta - 2 * a.slippage
        ch = nc.trade_charges("OPT", a.premium * q, (a.premium + pts) * q)["total"]
        out.append((d, (pts * q - ch) / (sl_p * q), pts * q - ch))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=os.path.join("trader", "data", "NIFTY_BANK_5minute.json"))
    p.add_argument("--rules", default="15/30,25/50", help="stop/target in premium points, comma separated")
    p.add_argument("--trend", action="store_true")
    p.add_argument("--fade", action="store_true")
    p.add_argument("--slippage", type=float, default=2.0)
    p.add_argument("--or-minutes", type=int, default=15)
    p.add_argument("--window-end", default="10:30")
    p.add_argument("--flat-by", default="15:15")
    p.add_argument("--delta", type=float, default=0.5)
    p.add_argument("--premium", type=float, default=800.0)
    p.add_argument("--lot", type=int, default=30)
    p.add_argument("--max-loss", type=float, default=1500.0)
    a = p.parse_args()
    S = nc.by_session(nc.parse_candles(nc.load_json(a.data)))
    days = list(S)
    if len(days) < 120:
        print("warning: only %d sessions; a quarter-by-quarter test wants a year (Yahoo keeps ~60 days)" % len(days))
    quarters = {}
    for d in days:
        quarters.setdefault("%d-Q%d" % (d.year, (d.month - 1) // 3 + 1), set()).add(d)
    quarters = {k: v for k, v in quarters.items() if len(v) >= 15}
    print("%d sessions %s to %s, %s the break%s, slippage %.1f pts a side, after Zerodha charges" % (
        len(days), days[0], days[-1], "FADING" if a.fade else "following", " with the 20-day trend" if a.trend
        else "", a.slippage))
    print("%-8s %7s %8s %11s " % ("rule", "trades", "avg R", "total Rs") + " ".join("%8s" % k for k in quarters)
          + "  quarters>0")
    for rule in a.rules.split(","):
        sl, tg = (float(x) for x in rule.split("/"))
        t = trades(S, (sl, tg), a)
        if not t:
            print("%-8s  no trades" % rule)
            continue
        cells, pos = [], 0
        for k, ds in quarters.items():
            r = [x[1] for x in t if x[0] in ds]
            if r:
                avg = sum(r) / len(r)
                pos += avg > 0
                cells.append("%+8.2f" % avg)
            else:
                cells.append("%8s" % "-")
        print("%-8s %7d %+8.2f %11s " % (rule, len(t), sum(x[1] for x in t) / len(t), nc.inr(sum(x[2] for x in t), 0))
              + " ".join(cells) + "  %d of %d" % (pos, len(quarters)))


if __name__ == "__main__":
    main()
