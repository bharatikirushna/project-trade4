#!/usr/bin/env python3
"""Bank Nifty opening-range breakout, tested with vectorbt over a grid of
stops and targets.

  pip install vectorbt
  python research/bnf_orb_vectorbt.py                                   # trader/data/NIFTY_BANK_5minute.json
  python research/bnf_orb_vectorbt.py --data path/to/NIFTY_BANK_5minute.json --window-end 10:30

The rule (the same one nse-entry and nse-banknifty use):
  * opening range = high and low of the first 15 minutes (09:15-09:30)
  * entry = the first 5-minute close beyond it, either side, with the bar
    ending inside the entry window (09:30-10:30 by default); up = buy the
    ATM CE, down = buy the ATM PE
  * stop and target in option premium points, flat by 15:15
Option moves are estimated from index moves with a fixed delta (0.5 for ATM),
because historical ATM premiums for every day are not in the file. That
ignores time decay, volatility changes and slippage: treat the results as a
ranking of settings, not as rupees you would have made.

Fills: entry at the signal bar's close; stops are checked on each later bar's
high and low; a bar that opens through the stop exits at its open
(StopMarket). Charges are Zerodha's (nse pack nsecore) per trade.
"""

import argparse
import datetime as dt
import os
import sys

import numpy as np
import pandas as pd
import vectorbt as vbt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "core"))
import nsecore as nc  # noqa: E402


def load(path):
    bars = nc.regular(nc.parse_candles(nc.load_json(path)))
    df = pd.DataFrame([(b.t, b.o, b.h, b.l, b.c) for b in bars], columns=["t", "open", "high", "low", "close"])
    return df.set_index(pd.DatetimeIndex(df.pop("t")))


def signals(df, or_minutes, window_end, flat_by):
    day = pd.Series(df.index.date, index=df.index)
    tod = pd.Series([t.time() for t in df.index], index=df.index)
    end = pd.Series([(t + pd.Timedelta(minutes=5)).time() for t in df.index], index=df.index)
    or_end = (dt.datetime.combine(dt.date.today(), nc.MARKET_OPEN) + dt.timedelta(minutes=or_minutes)).time()
    in_or = tod < or_end
    orh = df["high"][in_or].groupby(day[in_or]).max()
    orl = df["low"][in_or].groupby(day[in_or]).min()
    hi, lo = day.map(orh), day.map(orl)
    window = (tod >= or_end) & (end <= window_end)
    up = window & (df["close"] > hi)
    dn = window & (df["close"] < lo)
    any_sig = up | dn
    first = any_sig & (any_sig.astype(int).groupby(day).cumsum() == 1)
    flat = end == flat_by          # the bar that ends at the flat-by time
    return first & up, first & dn, flat, day


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--data", default=os.path.join("trader", "data", "NIFTY_BANK_5minute.json"))
    p.add_argument("--or-minutes", type=int, default=15)
    p.add_argument("--window-end", default="10:30")
    p.add_argument("--flat-by", default="15:15")
    p.add_argument("--delta", type=float, default=0.5)
    p.add_argument("--premium", type=float, default=800.0, help="typical ATM premium, for charges")
    p.add_argument("--lot", type=int, default=30)
    p.add_argument("--max-loss", type=float, default=1500.0)
    p.add_argument("--stops", default="10,15,20,25,30,40,50", help="stop sizes in premium points")
    p.add_argument("--rr", default="1,1.5,2,3", help="target as a multiple of the stop")
    a = p.parse_args()

    df = load(a.data)
    long_e, short_e, flat, day = signals(df, a.or_minutes, nc.parse_hhmm(a.window_end), nc.parse_hhmm(a.flat_by))
    stops = [float(x) for x in a.stops.split(",")]
    rrs = [float(x) for x in a.rr.split(",")]
    combos = [(s, r) for s in stops for r in rrs]
    cols = pd.MultiIndex.from_tuples(combos, names=["stop_pts", "rr"])
    close = df["close"]
    # stops as fractions of the entry price, in index points = premium points / delta
    sl = pd.DataFrame({c: (c[0] / a.delta) / close for c in combos})
    tp = pd.DataFrame({c: (c[0] * c[1] / a.delta) / close for c in combos})
    sl.columns = tp.columns = cols
    pf = vbt.Portfolio.from_signals(
        close, entries=long_e, exits=flat, short_entries=short_e, short_exits=flat,
        open=df["open"], high=df["high"], low=df["low"], sl_stop=sl, tp_stop=tp,
        stop_entry_price="close", stop_exit_price="stopmarket", size=1.0, init_cash=1e7, freq="5min")

    trades = pf.trades.records_readable
    days = sorted(set(day))
    mid = days[len(days) // 2]
    print("Bank Nifty ORB with vectorbt %s: %d sessions (%s to %s), %d signals, entries until %s, flat by %s, "
          "delta %.2f" % (vbt.__version__, len(days), days[0], days[-1], int((long_e | short_e).sum()),
                          a.window_end, a.flat_by, a.delta))
    print("%-14s %7s %6s %8s %9s %9s %12s" % ("stop/target", "trades", "win%", "avg R", "older", "recent", "net Rs"))
    rows = []
    for c in combos:
        t = trades[trades["Column"] == c]
        if t.empty:
            continue
        stop_p = c[0]
        lots = max(1, int(a.max_loss // (stop_p * a.lot + 160)))
        q = lots * a.lot
        rs, nets, dates = [], [], []
        for _, r in t.iterrows():
            pts = r["PnL"] * a.delta                       # index points -> premium points
            ch = nc.trade_charges("OPT", a.premium * q, (a.premium + pts) * q)["total"]
            net = pts * q - ch
            nets.append(net)
            rs.append(net / (stop_p * q))
            dates.append(pd.Timestamp(r["Entry Timestamp"]).date())
        rs = np.array(rs)
        old = rs[[d < mid for d in dates]]
        new = rs[[d >= mid for d in dates]]
        row = {"stop_pts": stop_p, "target_pts": stop_p * c[1], "lots": lots, "trades": len(rs),
               "win_pct": 100.0 * (rs > 0).mean(), "avg_R": rs.mean(), "older_R": old.mean() if len(old) else np.nan,
               "recent_R": new.mean() if len(new) else np.nan, "net_rs": sum(nets)}
        rows.append(row)
    res = pd.DataFrame(rows).sort_values("avg_R", ascending=False)
    for _, r in res.iterrows():
        print("%-14s %7d %5.0f%% %+8.2f %+9.2f %+9.2f %12s" % (
            "%g / %g" % (r.stop_pts, r.target_pts), r.trades, r.win_pct, r.avg_R, r.older_R, r.recent_R,
            nc.inr(r.net_rs, 0)))
    out = os.path.join(nc.tdir(), "research")
    os.makedirs(out, exist_ok=True)
    res.to_csv(os.path.join(out, "bnf_orb_grid.csv"), index=False)
    stable = res[(res.older_R > 0) & (res.recent_R > 0)]
    print("\npositive in both halves: %s" % (", ".join("%g/%g" % (r.stop_pts, r.target_pts)
                                                     for _, r in stable.iterrows()) or "none"))
    print("-> %s" % os.path.join(out, "bnf_orb_grid.csv"))
    print("Estimates from index moves at a fixed delta; small sample. Paper-trade a setting before trusting it.")


if __name__ == "__main__":
    main()
