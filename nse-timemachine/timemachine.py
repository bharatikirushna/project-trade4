#!/usr/bin/env python3
"""timemachine: replay a planned NSE trade before you risk a rupee.

  python timemachine.py run                 # trader/plan.json, 10,000 sessions, seed 19
  python timemachine.py run --sims 20000 --seed 7 --days 60 --write

Two answers:
  1. Monte Carlo: the rest of today rebuilt 10,000 times. Each 5-minute bar
     after the entry is drawn from the stock's own bars at that time of day
     in the previous sessions (as moves relative to the bar before), so
     morning bars come from mornings and the 15:00 bar from 15:00 bars.
  2. History: the same rule (ORB, same stop method, same R multiple, same
     flat-by time) re-run on every past session in the file.

Both report target-first, stop-first, still open at the flat-by time, the
average R, and the average R after Zerodha charges. A bar that touches both
the stop and the target counts as a stop (the worst case). A bar that opens
beyond the stop fills at its open, worse than -1R.
Needs 5-minute bars: kitedata.py fetch SYMBOL --interval 5minute --days 60.
"""

import argparse
import datetime as dt
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402


def walk(bars, entry, stop, target, sgn, after, until):
    """Walk real bars from `after` (exclusive start time) to `until`.
    Returns (outcome, exit_price)."""
    last = None
    for b in bars:
        if b.t < after:
            continue
        if b.t >= until:
            break
        last = b
        if sgn > 0:
            if b.o <= stop:
                return "stop", b.o
            if b.l <= stop:
                return "stop", stop
            if b.h >= target:
                return "target", max(target, b.o)
        else:
            if b.o >= stop:
                return "stop", b.o
            if b.h >= stop:
                return "stop", stop
            if b.l <= target:
                return "target", min(target, b.o)
    return "open", (last.c if last else entry)


def slot_library(sessions, before_day, step):
    """{bar start time: [(o,h,l,c) as ratios to the previous bar's close]}"""
    lib = {}
    for d, bars in sessions.items():
        if d >= before_day:
            continue
        prev = None
        for b in bars:
            if prev is not None and prev.c > 0:
                lib.setdefault(b.t.timetz().replace(tzinfo=None), []).append(
                    (b.o / prev.c, b.h / prev.c, b.l / prev.c, b.c / prev.c))
            prev = b
    return lib


def monte_carlo(plan, sessions, sims, seed, step):
    day = dt.date.fromisoformat(plan["date"])
    entry_t = nc.parse_hhmm(plan["entry_time"])
    flat_t = nc.parse_hhmm(plan["flat_by"])
    lib = slot_library(sessions, day, step)
    slots = []
    t = nc.at(day, entry_t)
    end = nc.at(day, flat_t)
    while t < end:
        k = t.timetz().replace(tzinfo=None)
        if lib.get(k):
            slots.append(lib[k])
        t += dt.timedelta(minutes=step)
    if not slots:
        raise SystemExit("error: no past bars between %s and %s to sample from" % (plan["entry_time"], plan["flat_by"]))
    rng = random.Random(seed)
    sgn = nc.side_sign(plan["side"])
    e, s, tg, R = plan["entry"], plan["stop"], plan["target"], plan["R"]
    counts = {"target": 0, "stop": 0, "open": 0}
    rs, closes = [], []
    for _ in range(sims):
        p = e
        out, px = "open", None
        for lib_slot in slots:
            o, h, l, c = rng.choice(lib_slot)
            O, H, L, C = p * o, p * h, p * l, p * c
            if sgn > 0:
                if O <= s:
                    out, px = "stop", O
                elif L <= s:
                    out, px = "stop", s
                elif H >= tg:
                    out, px = "target", max(tg, O)
            else:
                if O >= s:
                    out, px = "stop", O
                elif H >= s:
                    out, px = "stop", s
                elif L <= tg:
                    out, px = "target", min(tg, O)
            if out != "open":
                break
            p = C
        if out == "open":
            px = p
            closes.append(p)
        counts[out] += 1
        rs.append((px - e) * sgn / R)
    return counts, rs, closes, len(slots)


def history(plan, sessions, cfg, step):
    if plan.get("setup") != "orb":
        return None, "history replays the ORB rule only; this plan's setup is %s" % plan.get("setup")
    day = dt.date.fromisoformat(plan["date"])
    sgn = nc.side_sign(plan["side"])
    minutes = int(plan.get("or_minutes") or cfg["or_minutes"])
    w_open, w_close = (nc.parse_hhmm(x) for x in cfg["entry_window"])
    flat_t = nc.parse_hhmm(plan["flat_by"])
    method = plan["stop_method"]
    stop_frac = plan["R"] / plan["entry"]
    trades = []
    for d, bars in sessions.items():
        if d >= day:
            continue
        orr = nc.opening_range(bars, minutes)
        if not orr:
            continue
        hi, lo, end = orr
        lvl = hi if sgn > 0 else lo
        trig = None
        for b in bars:
            be = nc.bar_end(b, step)
            if b.t < end or be < nc.at(d, w_open):
                continue
            if be > nc.at(d, w_close):
                break
            if (b.c - lvl) * sgn > 0:
                trig = b
                break
        if not trig:
            continue
        e = trig.c
        if method.startswith("or-mid"):
            st = (hi + lo) / 2
        elif method.startswith(("or-far", "or-low", "or-high")):
            st = lo if sgn > 0 else hi
        else:  # price:/pct:/atr: -> the same distance as a fraction of the entry
            st = e * (1 - sgn * stop_frac)
        R = (e - st) * sgn
        if R <= 0:
            continue
        tg = e + sgn * plan["target_R"] * R
        out, px = walk(bars, e, st, tg, sgn, nc.bar_end(trig, step), nc.at(d, flat_t))
        trades.append({"date": d.isoformat(), "entry": e, "outcome": out, "R": round((px - e) * sgn / R, 2)})
    return trades, None


def cost_R(plan, cfg):
    qty = max(1, int(cfg["max_loss_per_trade"] // plan["R"]))
    ch = nc.trade_charges("EQ_INTRADAY", plan["entry"] * qty, plan["entry"] * qty, cfg=cfg)["total"]
    return ch / (qty * plan["R"]), qty


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("run")
    s.add_argument("--plan", default=None)
    s.add_argument("--sims", type=int, default=10000)
    s.add_argument("--seed", type=int, default=19)
    s.add_argument("--days", type=int, default=59, help="past sessions to learn from")
    s.add_argument("--interval", default="5minute")
    s.add_argument("--write", action="store_true")
    a = p.parse_args(argv)
    cfg = nc.load_config()
    plan = nc.load_json(a.plan or nc.tpath("plan.json"))
    if not plan:
        raise SystemExit("error: no plan; run nse-exit `exit.py plan --write` first")
    bars = nc.load_candles(plan["symbol"], a.interval)
    sessions = nc.by_session(bars)
    day = dt.date.fromisoformat(plan["date"])
    past = [d for d in sessions if d < day][-a.days:]
    if len(past) < 10:
        raise SystemExit("error: only %d past sessions of %s bars for %s; need 10+. Fetch more:\n"
                         "  python <nse-data>/kitedata.py fetch %s --interval %s --days 90"
                         % (len(past), a.interval, plan["symbol"], plan["symbol"], a.interval))
    keep = set(past) | {day}
    sessions = nc.OrderedDict((d, b) for d, b in sessions.items() if d in keep)
    step = nc.bar_minutes(bars)
    counts, rs, closes, nslots = monte_carlo(plan, sessions, a.sims, a.seed, step)
    cR, qty = cost_R(plan, cfg)
    n = float(a.sims)
    avg = sum(rs) / n
    print("TIME MACHINE  %s %s  entry %.2f  stop %.2f  target %.2f (%.2fR)  flat by %s" % (
        plan["symbol"], plan["side"].upper(), plan["entry"], plan["stop"], plan["target"], plan["target_R"],
        plan["flat_by"]))
    print("learned from %d past sessions (%s to %s), %d five-minute slots ahead, %d runs, seed %d" % (
        len(past), past[0], past[-1], nslots, a.sims, a.seed))
    print("")
    print("Monte Carlo     target first %5.1f%%   stop first %5.1f%%   open at %s %5.1f%%" % (
        counts["target"] / n * 100, counts["stop"] / n * 100, plan["flat_by"], counts["open"] / n * 100))
    if closes:
        qs = statistics.quantiles(closes, n=10) if len(closes) >= 10 else [min(closes), max(closes)]
        print("                if still open: price at %s, 10th-90th pct %.2f to %.2f" % (plan["flat_by"], qs[0], qs[-1]))
    print("                average %.3fR, after charges %.3fR (charges ~%.3fR at %d shares)" % (avg, avg - cR, cR, qty))
    trades, why = history(plan, sessions, cfg, step)
    hist_avg = None
    if trades is None:
        print("History         " + why)
    elif not trades:
        print("History         the rule never fired in %d past sessions" % len(past))
    else:
        h = {k: sum(1 for t in trades if t["outcome"] == k) for k in ("target", "stop", "open")}
        hist_avg = sum(t["R"] for t in trades) / len(trades)
        print("History         fired %d times in %d sessions: target %d, stop %d, open %d" % (
            len(trades), len(past), h["target"], h["stop"], h["open"]))
        print("                average %.3fR, after charges %.3fR" % (hist_avg, hist_avg - cR))
    bar = cfg["min_expectancy_r"]
    mc_net = avg - cR
    hs_net = None if hist_avg is None else hist_avg - cR
    print("")
    if mc_net >= bar and (hs_net is None or (hs_net >= bar and len(trades) >= 10)):
        verdict = "CLEARS your +%.2fR bar after charges" % bar
    elif mc_net < 0 and (hs_net is None or hs_net < 0):
        verdict = "NEGATIVE after charges: the odds are against this trade"
    elif hs_net is not None and len(trades) < 10:
        verdict = "TOO FEW past trades (%d) to trust; treat as a coin flip" % len(trades)
    else:
        verdict = "BELOW your +%.2fR bar: close to a coin flip after charges" % bar
    print("Verdict: " + verdict)
    print("A simulation built from the last %d sessions, not a forecast: results days, F&O ban, block deals "
          "and news can do what those sessions never did." % len(past))
    if a.write:
        out = {"plan": plan, "sims": a.sims, "seed": a.seed, "sessions": len(past),
               "mc": {"target_pct": counts["target"] / n * 100, "stop_pct": counts["stop"] / n * 100,
                      "open_pct": counts["open"] / n * 100, "avg_R": avg, "net_R": mc_net},
               "history": trades, "history_net_R": hs_net, "cost_R": cR, "verdict": verdict,
               "made_at": nc.now_ist(a.now).isoformat(timespec="seconds")}
        nc.save_json(nc.tpath("timemachine.json"), out)
        print("-> %s" % nc.tpath("timemachine.json"))


if __name__ == "__main__":
    main()
