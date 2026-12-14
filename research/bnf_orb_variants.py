#!/usr/bin/env python3
"""Bank Nifty opening-range breakout: the old 15/30 rule against the fixes
people usually try (wider stop, breakeven, trailing, time exit, gap filter,
range-scaled stop, earlier cutoff). Standard library only.

  python research/bnf_orb_variants.py        # reads trader/data/NIFTY_BANK_5minute.json

Same estimates as bnf_orb_vectorbt.py: option moves = index moves x delta
0.5, Zerodha charges per trade, sized to a Rs 1,500 max loss. A change is
only worth keeping if it improves both the older and the recent half.
"""
import sys, os, datetime as dt, statistics as stx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'core')); import nsecore as nc
S = nc.by_session(nc.load_candles("NIFTY BANK", "5minute"))
days = list(S); prev = {days[i]: S[days[i-1]][-1].c for i in range(1, len(days))}
D, LOT, PREM, MAXLOSS = 0.5, 30, 800.0, 1500.0
MID = days[len(days)//2]

def walk(bars, e, sgn, sl, tg, start, until, be_at=None, trail=None, tstop=None):
    """sl/tg in index points. be_at: move stop to entry once +be_at reached (from next bar).
    trail: once +be_at reached, trail stop at best - trail. tstop: time exit (datetime)."""
    stop = e - sgn*sl; tgt = e + sgn*tg if tg else None
    best = e; armed = False; last = None
    for b in bars:
        if b.t < start: continue
        if b.t >= until or (tstop and b.t >= tstop): break
        last = b
        if sgn > 0:
            if b.o <= stop: return ("stop" if stop < e else ("be" if stop == e else "trail")), b.o
            if b.l <= stop: return ("stop" if stop < e else ("be" if stop == e else "trail")), stop
            if tgt and b.h >= tgt: return "target", max(tgt, b.o)
            best = max(best, b.h)
        else:
            if b.o >= stop: return ("stop" if stop > e else ("be" if stop == e else "trail")), b.o
            if b.h >= stop: return ("stop" if stop > e else ("be" if stop == e else "trail")), stop
            if tgt and b.l <= tgt: return "target", min(tgt, b.o)
            best = min(best, b.l)
        # update for the NEXT bar
        if be_at and (best - e)*sgn >= be_at:
            armed = True
            new = e if not trail else best - sgn*trail
            if (new - stop)*sgn > 0: stop = new
    return "time", (last.c if last else e)

def bt(sl_p=15, tg_p=30, win_end="10:30", be_r=None, trail_r=None, tstop=None, gap_max=None, k_or=None, no_target=False):
    out = []
    for d in days:
        bars = S[d]; orr = nc.opening_range(bars, 15)
        if not orr: continue
        hi, lo, end = orr
        if gap_max and d in prev and abs(bars[0].o/prev[d]-1)*100 > gap_max: continue
        trig = None
        for b in bars:
            be_ = b.t + dt.timedelta(minutes=5)
            if b.t < end: continue
            if be_ > nc.at(d, nc.parse_hhmm(win_end)): break
            if b.c > hi: trig = (b, 1); break
            if b.c < lo: trig = (b, -1); break
        if not trig: continue
        b, sgn = trig; e = b.c
        if k_or: sl_i = max(k_or*(hi-lo), 30.0); 
        else: sl_i = sl_p / D
        tg_i = None if no_target else sl_i * (tg_p/sl_p)
        res, px = walk(bars, e, sgn, sl_i, tg_i, b.t+dt.timedelta(minutes=5), nc.at(d, dt.time(15,15)),
                       be_at=(be_r*sl_i if be_r else None), trail=(trail_r*sl_i if trail_r else None),
                       tstop=(nc.at(d, nc.parse_hhmm(tstop)) if tstop else None))
        slp = sl_i*D; lots = max(1, int(MAXLOSS // (slp*LOT + 160))); q = lots*LOT
        pts = (px-e)*sgn*D
        ch = nc.trade_charges("OPT", PREM*q, (PREM+pts)*q)["total"]
        out.append(((pts*q-ch)/(slp*q), res, d))
    rs = [r[0] for r in out]
    old = [r[0] for r in out if r[2] < MID]; new = [r[0] for r in out if r[2] >= MID]
    return len(rs), 100*sum(1 for r in rs if r > 0)/len(rs), sum(rs)/len(rs), sum(old)/len(old), sum(new)/len(new), \
           {k: sum(1 for r in out if r[1]==k) for k in ("target","stop","be","trail","time")}

if __name__ == "__main__":
    V = [
     ("OLD: 15/30", dict()),
     ("25/50 (wider stop)", dict(sl_p=25, tg_p=50)),
     ("25/50 + breakeven after +1R", dict(sl_p=25, tg_p=50, be_r=1.0)),
     ("25/50 + trail 1R after +1R, target 50", dict(sl_p=25, tg_p=50, be_r=1.0, trail_r=1.0)),
     ("25 stop, trail 1R after +1R, no target", dict(sl_p=25, tg_p=50, be_r=1.0, trail_r=1.0, no_target=True)),
     ("25/50 + exit by 12:30 if open", dict(sl_p=25, tg_p=50, tstop="12:30")),
     ("25/50 + skip gaps > 0.6%", dict(sl_p=25, tg_p=50, gap_max=0.6)),
     ("stop = 0.25 x OR width, 2R", dict(sl_p=25, tg_p=50, k_or=0.25)),
     ("stop = 0.35 x OR width, 2R", dict(sl_p=25, tg_p=50, k_or=0.35)),
     ("25/50, entries until 10:00", dict(sl_p=25, tg_p=50, win_end="10:00")),
     ("20/60", dict(sl_p=20, tg_p=60)),
     ("20/60 + breakeven after +1R", dict(sl_p=20, tg_p=60, be_r=1.0)),
    ]
    print("%-42s %6s %6s %8s %8s %8s  %s" % ("rule (62 Kite sessions)", "trades", "win%", "avg R", "older", "recent", "how trades ended"))
    for name, kw in V:
        n, w, a, o, r, ends = bt(**kw)
        print("%-42s %6d %5.0f%% %+8.2f %+8.2f %+8.2f  %s" % (name, n, w, a, o, r, " ".join("%s %d" % (k, v) for k, v in ends.items() if v)))
