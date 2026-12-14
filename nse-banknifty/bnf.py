#!/usr/bin/env python3
"""bnf: Bank Nifty option buying on the same scan -> entry -> plan -> risk -> broker chain.

  python bnf.py expiry                              # this month's expiry, days left, lot size if known
  python bnf.py pick --spot 59240 --side long       # ATM CE for long, ATM PE for short
  python bnf.py pick --side long --chain chain.json # take symbol, lot, freeze qty from a Kite MCP option_chain result
  python bnf.py from-entry --chain chain.json       # use the ORB trigger on NIFTY BANK from nse-entry
  python bnf.py plan --premium 412.5 --write        # 15-pt stop, 30-pt target (config), sized in lots
  python bnf.py plan --premium 412.5 --sl-points 20 --target-points 40 --lots 1 --write
  python bnf.py replay-plan --write                 # option plan -> index plan, so nse-timemachine can replay it

Buying options only: the most you can lose is what you pay, and nse-risk
blocks option selling. Zerodha does not take SL-M orders for options, so the
stop is an SL (stop-limit) with a limit a few points beyond the trigger.
Bank Nifty has monthly expiries only (last Tuesday); the lot size comes from
Kite's instrument data, never assumed.
"""

import argparse
import calendar
import datetime as dt
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402

UNDERLYING = "NIFTY BANK"
STRIKE_STEP = 100


def monthly_expiry(year, month):
    """Last Tuesday of the month, moved earlier if it is a holiday."""
    last = dt.date(year, month, calendar.monthrange(year, month)[1])
    d = last - dt.timedelta(days=(last.weekday() - 1) % 7)
    while not nc.is_trading_day(d):
        d -= dt.timedelta(days=1)
    return d


def current_expiry(today):
    e = monthly_expiry(today.year, today.month)
    if today > e:
        y, m = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        e = monthly_expiry(y, m)
    return e


def symbol_for(expiry, strike, opt):
    return "BANKNIFTY%s%s%d%s" % (expiry.strftime("%y"), expiry.strftime("%b").upper(), int(strike), opt)


def load_chain(path):
    obj = nc.load_json(path)
    if isinstance(obj, list) and obj and isinstance(obj[0], dict) and obj[0].get("type") == "text":
        obj = json.loads(obj[0]["text"])
    data = obj.get("data", obj)
    return data


def find_in_chain(chain, strike, opt):
    for row in chain.get("strikes", []):
        if int(row.get("strike", 0)) == int(strike):
            leg = row.get("call" if opt == "CE" else "put")
            if leg:
                return leg
    return None


def cmd_expiry(a):
    today = nc.now_ist(a.now).date()
    e = current_expiry(today)
    print("Bank Nifty monthly expiry: %s (%d trading days away)%s" % (
        e.strftime("%a %d %b %Y"), sum(1 for i in range((e - today).days + 1)
                                        if nc.is_trading_day(today + dt.timedelta(days=i))) - 1,
        "  <- TODAY: expiring contracts stop at 15:30" if e == today else ""))
    opt = nc.load_json(nc.tpath("option.json"))
    if opt:
        print("last pick: %s lot %s" % (opt.get("tradingsymbol"), opt.get("lot_size")))


def pick(spot, side, chain=None, expiry=None, step=STRIKE_STEP):
    opt = "CE" if side == "long" else "PE"
    strike = int(round(spot / float(step)) * step)
    info = {"underlying": UNDERLYING, "spot": spot, "side": side, "option_type": opt, "strike": strike}
    if chain:
        leg = find_in_chain(chain, strike, opt)
        if not leg:
            raise SystemExit("error: strike %d %s is not in the chain file (page the option_chain near the money)"
                             % (strike, opt))
        info.update(tradingsymbol=leg["tradingsymbol"], exchange=leg.get("exchange", "NFO"),
                    lot_size=int(leg["lot_size"]), tick=float(leg.get("tick_size") or 0.05),
                    freeze_qty=int(leg.get("freeze_quantity") or 0) or None, expiry=leg.get("expiry_date"),
                    instrument_token=leg.get("instrument_token"))
    else:
        e = expiry or current_expiry(nc.now_ist().date())
        info.update(tradingsymbol=symbol_for(e, strike, opt), exchange="NFO", lot_size=None, tick=0.05,
                    freeze_qty=None, expiry=e.isoformat())
    return info


def cmd_pick(a):
    spot = a.spot
    if spot is None:
        q = nc.price_of(UNDERLYING)
        spot = q and q.get("last")
    if not spot:
        raise SystemExit("error: pass --spot, or import a NIFTY BANK quote into trader/prices.json")
    chain = load_chain(a.chain) if a.chain else None
    info = pick(float(spot), a.side, chain, dt.date.fromisoformat(a.expiry) if a.expiry else None)
    nc.save_json(nc.tpath("option.json"), info)
    print("%s Bank Nifty %.2f -> ATM %d %s: %s, expiry %s, lot %s%s" % (
        a.side.upper(), info["spot"], info["strike"], info["option_type"], info["tradingsymbol"], info["expiry"],
        info["lot_size"] or "UNKNOWN (pass --chain or --lot-size to plan)",
        (", freeze %d" % info["freeze_qty"]) if info.get("freeze_qty") else ""))
    print("-> %s   next: quote the premium (Kite MCP ltp NFO:%s), then bnf.py plan --premium P"
          % (nc.tpath("option.json"), info["tradingsymbol"]))


def cmd_from_entry(a):
    ent = nc.load_json(nc.tpath("entry.json"), {}) or {}
    if ent.get("symbol") not in (UNDERLYING, "BANKNIFTY") or ent.get("state") != "triggered":
        raise SystemExit("error: trader/entry.json is not a triggered NIFTY BANK entry "
                         "(run: entry.py check \"NIFTY BANK\")")
    a.spot, a.side = ent["entry_price"], ent["side"]
    cmd_pick(a)


def option_plan(opt, premium, sl_pts, tgt_pts, cfg, lots=None, now=None):
    now = now or nc.now_ist()
    o = cfg["options"]
    tick = opt.get("tick") or 0.05
    lot = opt.get("lot_size")
    if not lot:
        raise SystemExit("error: lot size unknown; pass --lot-size from Kite's instrument data")
    stop = nc.round_tick(premium - sl_pts, tick, "down")
    target = nc.round_tick(premium + tgt_pts, tick, "down")
    if stop <= 0:
        raise SystemExit("REFUSED: a %g-point stop on a %.2f premium is at or below zero" % (sl_pts, premium))

    def loss(n):
        q = n * lot
        return q * (premium - stop) + nc.trade_charges("OPT", premium * q, stop * q, cfg=cfg)["total"]

    max_loss = cfg["max_loss_per_trade"]
    by_loss = 0
    while loss(by_loss + 1) <= max_loss and by_loss < 1000:
        by_loss += 1
    cap = int(lots or o["max_lots"])
    n = min(by_loss, cap)
    cash = cfg["capital"] * (1 - cfg["cash_buffer_pct"] / 100.0)
    while n > 0 and premium * n * lot > cash:
        n -= 1
    if n < 1:
        raise SystemExit("REFUSED: one lot (%d) loses %s at the stop with charges, over your %s max loss "
                         "(or the premium is more than your free cash)" % (lot, nc.inr(loss(1)), nc.inr(max_loss)))
    q = n * lot
    gain = q * (target - premium) - nc.trade_charges("OPT", premium * q, target * q, cfg=cfg)["total"]
    warns = []
    w0, w1 = (nc.at(now.date(), nc.parse_hhmm(x)) for x in o["window"])
    if not (w0 <= now <= w1):
        warns.append("outside your options window %s-%s" % tuple(o["window"]))
    if opt.get("expiry") == now.date().isoformat():
        warns.append("EXPIRY DAY: premiums decay fast and expiring contracts stop at 15:30")
    fz = opt.get("freeze_qty")
    trade = {"symbol": opt["tradingsymbol"], "underlying_symbol": UNDERLYING, "side": "long",
             "option_side": opt["side"], "entry": premium, "stop": stop, "target": target, "qty": q, "lots": n,
             "lot_size": lot, "freeze_qty": fz, "autoslice": bool(fz and q > fz),
             "loss_at_stop": nc.r2(loss(n)), "gain_at_target": nc.r2(gain), "reward_risk": round(tgt_pts / sl_pts, 2),
             "flat_by": cfg["flat_by"], "decided_by": "max loss" if by_loss < cap else "max lots", "warnings": warns}
    return trade


def orders_for(opt, t, cfg):
    tick = opt.get("tick") or 0.05
    product = cfg["options"].get("product", "MIS")
    base = {"exchange": opt.get("exchange", "NFO"), "tradingsymbol": opt["tradingsymbol"], "quantity": t["qty"],
            "product": product, "variety": "regular", "validity": "DAY", "tag": "nsedtbnf"}
    if t.get("autoslice"):
        base["autoslice"] = True
    entry = dict(base, role="entry", transaction_type="BUY", order_type="LIMIT",
                 price=nc.round_tick(t["entry"] + 2 * tick, tick, "up"))
    sl_limit = nc.round_tick(max(t["stop"] - max(2.0, t["entry"] * 0.01), tick), tick, "down")
    stop = dict(base, role="stop", after="entry fills", transaction_type="SELL", order_type="SL",
                trigger_price=t["stop"], price=sl_limit)
    target = dict(base, role="target", after="alerts ring the target; cancel the stop order first",
                  transaction_type="SELL", order_type="LIMIT", price=t["target"])
    return [entry, stop, target]


def cmd_plan(a):
    cfg = nc.load_config()
    if not cfg["allow_options"]:
        raise SystemExit("REFUSED: options are off (allow_options: false)")
    opt = nc.load_json(nc.tpath("option.json"))
    if not opt:
        raise SystemExit("error: no trader/option.json; run bnf.py pick first")
    if a.lot_size:
        opt["lot_size"] = a.lot_size
    o = cfg["options"]
    t = option_plan(opt, a.premium, a.sl_points or o["sl_points"], a.target_points or o["target_points"], cfg,
                    a.lots, nc.now_ist(a.now))
    print("BUY %d lot(s) x %d = %d %s @ %.2f" % (t["lots"], t["lot_size"], t["qty"], t["symbol"], t["entry"]))
    print("  stop %.2f -> lose %s with charges (max %s); target %.2f -> make %s after charges" % (
        t["stop"], nc.inr(t["loss_at_stop"]), nc.inr(cfg["max_loss_per_trade"]), t["target"], nc.inr(t["gain_at_target"])))
    print("  premium paid %s; decided by %s%s" % (nc.inr(t["entry"] * t["qty"]), t["decided_by"],
                                                  "; autoslice on (over freeze qty)" if t["autoslice"] else ""))
    for w in t["warnings"]:
        print("  WARNING: " + w)
    if a.write:
        orders = orders_for(opt, t, cfg)
        nc.save_json(nc.tpath("orders.json"), {"made_at": nc.now_ist(a.now).isoformat(timespec="seconds"),
                                               "trade": t, "orders": orders})
        plan = {"symbol": t["symbol"], "exchange": "NFO", "side": "long", "entry": t["entry"], "stop": t["stop"],
                "target": t["target"], "R": nc.r2(t["entry"] - t["stop"]), "target_R": t["reward_risk"],
                "flat_by": cfg["flat_by"], "date": nc.now_ist(a.now).date().isoformat(),
                "entry_time": nc.now_ist(a.now).strftime("%H:%M"), "setup": "option", "option": opt}
        nc.save_json(nc.tpath("plan.json"), plan)
        for i, x in enumerate(orders, 1):
            print("  %d. %-6s %s %d %s %s %s" % (i, x["role"], x["transaction_type"], x["quantity"], x["tradingsymbol"],
                                                x["order_type"], x.get("trigger_price") or x.get("price")))
        print("-> orders.json and plan.json (alerts --from-plan watches the premium). Next: nse-risk")


def cmd_replay_plan(a):
    """Turn the option plan into an index plan (premium points / delta) so the
    Time Machine can replay it on NIFTY BANK 5-minute bars."""
    cfg = nc.load_config()
    ent = nc.load_json(nc.tpath("entry.json"), {}) or {}
    opt = nc.load_json(nc.tpath("option.json"))
    if not opt:
        raise SystemExit("error: run bnf.py pick first")
    d = a.delta or cfg["options"]["delta"]
    sl = (a.sl_points or cfg["options"]["sl_points"]) / d
    tg = (a.target_points or cfg["options"]["target_points"]) / d
    sgn = nc.side_sign(opt["side"])
    e = float(opt["spot"])
    tick = nc.tick_for(e, "INDEX")
    plan = {"symbol": UNDERLYING, "side": opt["side"], "entry": e,
            "stop": nc.round_tick(e - sgn * sl, tick, "down" if sgn > 0 else "up"),
            "target": nc.round_tick(e + sgn * tg, tick, "down" if sgn > 0 else "up"), "R": nc.r2(sl),
            "target_R": round(tg / sl, 2), "stop_method": "pct:%.4f" % (sl / e * 100), "target_method": "%gR" % (tg / sl),
            "flat_by": a.flat_by or cfg["flat_by"],
            "date": ent.get("date") or nc.now_ist(a.now).date().isoformat(),
            "entry_time": ent.get("trigger_time") or nc.now_ist(a.now).strftime("%H:%M"),
            "setup": ent.get("setup", "manual") if ent.get("symbol") == UNDERLYING else "manual",
            "or_minutes": ent.get("or_minutes", cfg["or_minutes"]), "from_option": opt["tradingsymbol"], "delta": d}
    print("index plan: %s %s entry %.2f stop %.2f target %.2f (%.0f / %.0f index points at delta %.2f)" % (
        UNDERLYING, plan["side"], e, plan["stop"], plan["target"], sl, tg, d))
    print("caveat: delta drifts as the index moves and premium decays with time, so this replay is approximate")
    if a.write:
        nc.save_json(nc.tpath("plan_index.json"), plan)
        print("-> %s   run: timemachine.py run --plan %s" % (nc.tpath("plan_index.json"), nc.tpath("plan_index.json")))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("expiry").set_defaults(fn=cmd_expiry)
    for name, fn in (("pick", cmd_pick), ("from-entry", cmd_from_entry)):
        s = sub.add_parser(name)
        if name == "pick":
            s.add_argument("--spot", type=float)
            s.add_argument("--side", default="long", choices=["long", "short"])
        s.add_argument("--chain", help="saved Kite MCP option_chain result (JSON)")
        s.add_argument("--expiry", help="YYYY-MM-DD; default this month's")
        s.set_defaults(fn=fn)
    s = sub.add_parser("plan")
    s.add_argument("--premium", type=float, required=True)
    s.add_argument("--sl-points", type=float)
    s.add_argument("--target-points", type=float)
    s.add_argument("--lots", type=int)
    s.add_argument("--lot-size", type=int)
    s.add_argument("--write", action="store_true")
    s.set_defaults(fn=cmd_plan)
    s = sub.add_parser("replay-plan")
    s.add_argument("--delta", type=float)
    s.add_argument("--sl-points", type=float)
    s.add_argument("--target-points", type=float)
    s.add_argument("--flat-by")
    s.add_argument("--write", action="store_true")
    s.set_defaults(fn=cmd_replay_plan)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
