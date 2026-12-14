#!/usr/bin/env python3
"""Swing-trading ideas on NSE F&O stocks (daily bars, delivery, long only),
scored year by year after costs and against the market's own drift.

  pip install pandas
  python <nse-data>/kitedata.py fetch-universe --interval day --days 1830   # 5 years, Yahoo
  python research/swing_ideas.py

The ideas were fixed before any results were seen:
  breakout  close above the highest close of the last 20 days, stock above its
            200-day average; stop 2 x ATR(14); exit on a close below the lowest
            close of the last 10 days, or after 30 days
  rsi2      stock above its 200-day average and RSI(2) below 10 (a short dip in
            an uptrend); exit when the close is back above the 5-day average,
            or after 10 days; disaster stop 3 x ATR
  flag      the scanner's bull flag (6%+ pole over 5 days, then a 3-day range
            under 4%); stop 2 x ATR; exit on a 10-day closing low, or 20 days

Signals use the close of day t; entry is at the open of day t+1. Costs per
round trip: 0.25% (delivery STT 0.1% each side, exchange, stamp, DP charge,
GST) plus 0.10% slippage per side = 0.45%.

The yardstick ("drift") is what you'd make buying any stock that is above its
200-day average at the next open and holding it the same number of days. A
rule only shows skill if it beats that, after costs, in most years.

Caveat: the universe is today's F&O list, so stocks that fell out of it in
the past are missing. That flatters every long rule and the drift alike; the
comparison between them is the useful part.
"""

import argparse
import json
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core"))
import nsecore as nc  # noqa: E402

COST = 0.0025 + 2 * 0.0010


def frame(symbol):
    obj = nc.load_json(nc.data_path(symbol, "day"))
    if not obj:
        return None
    df = pd.DataFrame(obj["candles"], columns=["t", "o", "h", "l", "c", "v"])
    df["t"] = pd.to_datetime(df["t"].str[:10])
    df = df.set_index("t").astype(float)
    df = df[(df.c > 0) & (df.o > 0)]
    if len(df) < 260:
        return None
    c = df.c
    df["sma200"] = c.rolling(200).mean()
    df["sma5"] = c.rolling(5).mean()
    df["hi20"] = c.shift(1).rolling(20).max()
    df["lo10"] = c.shift(1).rolling(10).min()
    tr = pd.concat([df.h - df.l, (df.h - c.shift()).abs(), (df.l - c.shift()).abs()], axis=1).max(axis=1)
    df["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / 2, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / 2, adjust=False).mean()
    df["rsi2"] = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    df["pole"] = c.shift(3) / c.shift(8) - 1
    df["band"] = (df.h.rolling(3).max() - df.l.rolling(3).min()) / c
    return df


def signals(df, idea):
    up = df.c > df.sma200
    if idea == "breakout":
        return up & (df.c > df.hi20)
    if idea == "rsi2":
        return up & (df.rsi2 < 10)
    if idea == "flag":
        return (df.pole >= 0.06) & (df.band <= 0.04) & (df.c >= df.c.shift(3) * 0.97)
    raise ValueError(idea)


def trade(df, i, idea):
    """Enter at the open of bar i+1; return (exit index, gross return)."""
    n = len(df)
    if i + 1 >= n:
        return None
    o, h, l, c = df.o.values, df.h.values, df.l.values, df.c.values
    e = o[i + 1]
    k = 3.0 if idea == "rsi2" else 2.0
    stop = e - k * df.atr.values[i]
    maxd = {"breakout": 30, "rsi2": 10, "flag": 20}[idea]
    for j in range(i + 1, min(n, i + 1 + maxd)):
        if j > i + 1 and o[j] <= stop:
            return j, o[j] / e - 1
        if l[j] <= stop:
            return j, stop / e - 1
        if idea == "rsi2":
            if c[j] > df.sma5.values[j]:
                return j, c[j] / e - 1
        elif c[j] < df.lo10.values[j]:
            return j, c[j] / e - 1
    j = min(n, i + 1 + maxd) - 1
    return j, c[j] / e - 1


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--universe", default=os.path.join(ROOT, "nse-data", "fno_universe.json"))
    p.add_argument("--ideas", default="breakout,rsi2,flag")
    a = p.parse_args()
    syms = json.load(open(a.universe, encoding="utf-8-sig"))["symbols"]
    frames = {s: f for s in syms for f in [frame(s)] if f is not None}
    if not frames:
        raise SystemExit("no daily candles; run: kitedata.py fetch-universe --interval day --days 1830")
    print("%d stocks, daily bars %s to %s; cost %.2f%% per round trip; long only, next-day open entry" % (
        len(frames), min(f.index[0] for f in frames.values()).date(), max(f.index[-1] for f in frames.values()).date(),
        COST * 100))
    rows = []
    for idea in a.ideas.split(","):
        for s, df in frames.items():
            sig = signals(df, idea).values
            up = (df.c > df.sma200).values
            i, n = 200, len(df)
            while i < n - 1:
                if sig[i]:
                    r = trade(df, i, idea)
                    if r:
                        j, g = r
                        hold = j - i
                        # drift: same stock, same entry, same holding, any day above the 200-day average
                        rows.append({"idea": idea, "sym": s, "year": df.index[i + 1].year, "gross": g,
                                     "net": g - COST, "hold": hold})
                        i = j + 1
                        continue
                i += 1
    # drift baseline: every stock-day above its 200-day average, held 10 days, next-open entry
    drift = []
    for s, df in frames.items():
        o, c = df.o.values, df.c.values
        up = (df.c > df.sma200).values
        for i in range(200, len(df) - 11, 5):
            if up[i]:
                drift.append({"year": df.index[i + 1].year, "ret": c[i + 10] / o[i + 1] - 1 - COST})
    t = pd.DataFrame(rows)
    dr = pd.DataFrame(drift)
    years = sorted(t.year.unique())
    dby = dr.groupby("year").ret.mean()
    print("\navg net return per trade (after costs); 'edge' = minus the 10-day drift of uptrending stocks")
    print("%-9s %6s %5s %6s %7s %7s  " % ("idea", "trades", "win%", "hold", "avg", "edge")
          + " ".join("%7s" % y for y in years) + "  yrs edge>0")
    print("%-9s %6s %5s %6s %+6.2f%% %7s  " % ("drift", len(dr), "", "10d", dr.ret.mean() * 100, "")
          + " ".join("%+6.2f%%" % (dby.get(y, np.nan) * 100) for y in years))
    for idea, g in t.groupby("idea", sort=False):
        by = g.groupby("year").net.mean()
        cells, pos = [], 0
        for y in years:
            if y in by:
                e = by[y] - dby.get(y, 0)
                pos += e > 0
                cells.append("%+6.2f%%" % (by[y] * 100))
            else:
                cells.append("%7s" % "-")
        edge = g.net.mean() - dr.ret.mean()
        print("%-9s %6d %4.0f%% %5.1fd %+6.2f%% %+6.2f%%  " % (idea, len(g), (g.net > 0).mean() * 100, g.hold.mean(),
                                                            g.net.mean() * 100, edge * 100)
              + " ".join(cells) + "  %d of %d" % (pos, len(years)))
    out = os.path.join(nc.tdir(), "research")
    os.makedirs(out, exist_ok=True)
    t.to_csv(os.path.join(out, "swing_trades.csv"), index=False)
    print("\n-> %s" % os.path.join(out, "swing_trades.csv"))


if __name__ == "__main__":
    main()
