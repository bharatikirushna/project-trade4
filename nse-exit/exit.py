#!/usr/bin/env python3
"""exit: set the stop and the target before you enter.

  python exit.py plan                              # from trader/entry.json: stop at the OR midpoint, 2R
  python exit.py plan --stop or-far --target 1.5R  # far side of the range
  python exit.py plan --stop pct:0.8 --target price:1310
  python exit.py plan --stop atr:0.3               # 0.3 x the 14-day ATR
  python exit.py plan --symbol SBIN --side long --entry 1132 --stop price:1124 --target 2R
  add --write to save trader/plan.json

Stops round away from the entry to the NSE tick, targets round toward it.
Refuses a stop on the wrong side, a target on the wrong side, or a stop so
tight that charges and one tick of slippage eat the trade.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402


def make_plan(entry, side, stop_spec, target_spec, cfg, or_high=None, or_low=None, atr_value=None, tick=None,
              symbol=None):
    sgn = nc.side_sign(side)
    tick = tick or nc.tick_for(entry)
    kind, _, arg = stop_spec.partition(":")
    if kind in ("or-mid", "or-far", "or-low", "or-high"):
        if or_high is None or or_low is None:
            raise SystemExit("error: --stop %s needs an opening range (run nse-entry first, or use price:/pct:/atr:)"
                             % kind)
        if kind == "or-mid":
            raw = (or_high + or_low) / 2
        elif kind == "or-far":
            raw = or_low if sgn > 0 else or_high
        else:
            raw = or_low if kind == "or-low" else or_high
    elif kind == "price":
        raw = float(arg)
    elif kind == "pct":
        raw = entry * (1 - sgn * float(arg) / 100)
    elif kind == "atr":
        if not atr_value:
            raise SystemExit("error: --stop atr:K needs daily candles (kitedata.py fetch SYMBOL --interval day)")
        raw = entry - sgn * float(arg) * atr_value
    else:
        raise SystemExit("error: unknown stop %r (or-mid, or-far, price:X, pct:X, atr:K)" % stop_spec)
    stop = nc.round_tick(raw, tick, "down" if sgn > 0 else "up")
    if (stop - entry) * sgn >= 0:
        raise SystemExit("REFUSED: the stop %.2f is not %s the entry %.2f" % (stop, "below" if sgn > 0 else "above",
                                                                              entry))
    R = abs(entry - stop)
    t = target_spec.strip()
    if t.lower().endswith("r"):
        tr = float(t[:-1])
        target = nc.round_tick(entry + sgn * tr * R, tick, "down" if sgn > 0 else "up")
    elif t.startswith("price:"):
        target = float(t.split(":", 1)[1])
    else:
        raise SystemExit("error: unknown target %r (2R, 1.5R, price:X)" % t)
    if (target - entry) * sgn <= 0:
        raise SystemExit("REFUSED: the target %.2f is not %s the entry %.2f" % (
            target, "above" if sgn > 0 else "below", entry))
    target_R = abs(target - entry) / R
    problems = []
    if R < 3 * tick:
        problems.append("stop is %.2f away, under 3 ticks (%.2f)" % (R, 3 * tick))
    if R / entry < 0.001:
        problems.append("stop is %.3f%% away, under 0.1%%: noise will take it" % (R / entry * 100))
    # costs per share at the size the budget would take
    qty = max(1, int(cfg["max_loss_per_trade"] // R))
    ch = nc.trade_charges("EQ_INTRADAY", entry * qty, target * qty, cfg=cfg)["total"]
    cost_R = ch / (qty * R)
    if cost_R > 0.25:
        problems.append("charges are %.2fR of this trade; widen the stop or skip" % cost_R)
    return {"symbol": symbol, "side": side, "entry": entry, "stop": stop, "target": r2(target), "R": nc.r2(R),
            "target_R": round(target_R, 2), "tick": tick, "stop_method": stop_spec, "target_method": target_spec,
            "stop_pct": round(R / entry * 100, 3), "flat_by": cfg["flat_by"], "or_high": or_high, "or_low": or_low,
            "cost_R_est": round(cost_R, 3), "qty_est": qty, "problems": problems}


def r2(x):
    return nc.r2(x)


def daily_atr(symbol):
    bars = nc.load_candles(symbol, "day", required=False)
    return nc.atr(bars, 14) if bars else None


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("plan")
    s.add_argument("--stop", default="or-mid")
    s.add_argument("--target", default="2R")
    s.add_argument("--symbol", type=str.upper)
    s.add_argument("--side", choices=["long", "short"])
    s.add_argument("--entry", type=float)
    s.add_argument("--tick", type=float, help="instrument tick size if you know it (Kite instrument tick_size)")
    s.add_argument("--write", action="store_true")
    a = p.parse_args(argv)
    cfg = nc.load_config()
    ent = nc.load_json(nc.tpath("entry.json"), {}) or {}
    symbol = a.symbol or ent.get("symbol")
    side = a.side or ent.get("side") or "long"
    entry = a.entry if a.entry is not None else ent.get("entry_price")
    if not symbol or entry is None:
        raise SystemExit("error: no triggered entry in trader/entry.json; pass --symbol, --side and --entry")
    if a.entry is None and ent.get("state") != "triggered":
        raise SystemExit("error: trader/entry.json is %s, not triggered" % ent.get("state"))
    same = ent.get("symbol") == symbol
    plan = make_plan(float(entry), side, a.stop, a.target, cfg,
                     ent.get("or_high") if same else None, ent.get("or_low") if same else None,
                     daily_atr(symbol) if a.stop.startswith("atr") else None, a.tick, symbol)
    plan.update({"date": ent.get("date") if same else nc.now_ist(a.now).date().isoformat(),
                 "entry_time": ent.get("trigger_time") if same else nc.now_ist(a.now).strftime("%H:%M"),
                 "setup": ent.get("setup", "manual") if same else "manual",
                 "or_minutes": ent.get("or_minutes", cfg["or_minutes"]),
                 "interval": "%dminute" % ent.get("interval_min", 5)})
    q = nc.price_of(symbol)
    if q and q.get("upper_circuit") and q.get("lower_circuit"):
        if not (q["lower_circuit"] < plan["stop"] < q["upper_circuit"]) or \
                not (q["lower_circuit"] < plan["target"] < q["upper_circuit"]):
            plan["problems"].append("stop or target is outside today's circuit band %.2f-%.2f" % (
                q["lower_circuit"], q["upper_circuit"]))
    print("%s %s  entry %.2f  stop %.2f (%s)  target %.2f (%.2fR)" % (
        symbol, side.upper(), plan["entry"], plan["stop"], a.stop, plan["target"], plan["target_R"]))
    print("  risk %.2f a share (%.2f%%), tick %.2f, flat by %s (Zerodha squares off MIS at 15:25)" % (
        plan["R"], plan["stop_pct"], plan["tick"], plan["flat_by"]))
    print("  charges at ~%d shares: about %.2fR of the trade" % (plan["qty_est"], plan["cost_R_est"]))
    for pr in plan["problems"]:
        print("  WARNING: " + pr)
    if a.write:
        if plan["problems"] and any("under" in x or "charges" in x for x in plan["problems"]):
            raise SystemExit("REFUSED to write: fix the warnings above first")
        nc.save_json(nc.tpath("plan.json"), plan)
        print("-> %s" % nc.tpath("plan.json"))


if __name__ == "__main__":
    main()
