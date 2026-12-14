#!/usr/bin/env python3
"""size: turn trader/plan.json into one sized MIS order for Zerodha.

  python size.py                       # uses trader/config.json
  python size.py --capital 100000 --max-loss 500
  python size.py --write               # -> trader/orders.json

Finds the whole shares that fit four limits and says which one decided:
  1. max loss per trade: shares x risk-per-share + round-trip charges
  2. position cap: margin for this trade <= max_position_pct of capital
  3. free cash: margin <= capital - cash buffer - margin already in use
  4. at least 1 share (else it refuses, never shrinks the stop)
MIS margin = value / mis_leverage (Zerodha equity MIS: 5x, 20%).

Writes three legs: the entry (LIMIT), the protective stop (SL-M, placed
after the entry fills) and the target (placed by you when alerts ring;
Zerodha has no OCO for MIS, so a resting target plus a resting stop could
both fill). Nothing is placed here.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402


def margin_in_use():
    pf = nc.load_json(nc.tpath("portfolio.json"), {}) or {}
    return sum(abs(p.get("qty", 0)) * p.get("avg", 0) / max(p.get("leverage", 1), 1)
               for p in (pf.get("positions") or {}).values())


def size(plan, cfg, entry_price=None):
    sgn = nc.side_sign(plan["side"])
    e = float(entry_price or plan["entry"])
    stop, target = plan["stop"], plan["target"]
    R = (e - stop) * sgn
    if R <= 0:
        return None, "the live price %.2f is already through the stop %.2f" % (e, stop)
    cap, lev = float(cfg["capital"]), float(cfg["mis_leverage"])
    max_loss = float(cfg["max_loss_per_trade"])
    free = cap * (1 - cfg["cash_buffer_pct"] / 100.0) - margin_in_use()
    pos_cap = cap * cfg["max_position_pct"] / 100.0

    def loss(q):
        buy, sell = (e * q, stop * q) if sgn > 0 else (stop * q, e * q)
        return q * R + nc.trade_charges("EQ_INTRADAY", buy, sell, cfg=cfg)["total"]

    limits = {"max loss": int(max_loss // R), "position cap": int(pos_cap * lev // e),
              "free cash": int(max(free, 0) * lev // e)}
    q = min(limits.values())
    while q > 0 and loss(q) > max_loss:
        q -= 1
    decided = "max loss (incl. charges)" if q < min(limits.values()) else min(limits, key=limits.get)
    if q < 1:
        return None, ("one share loses %s at the stop with charges, over your %s max loss; the stop is too wide "
                      "for this budget (not shrinking it)" % (nc.inr(loss(1)), nc.inr(max_loss)))
    buy, sell = (e * q, target * q) if sgn > 0 else (target * q, e * q)
    win_ch = nc.trade_charges("EQ_INTRADAY", buy, sell, cfg=cfg)["total"]
    return {"qty": q, "entry": e, "value": nc.r2(e * q), "margin": nc.r2(e * q / lev),
            "loss_at_stop": nc.r2(loss(q)), "gain_at_target": nc.r2(q * (target - e) * sgn - win_ch),
            "limits": limits, "decided_by": decided, "free_cash": nc.r2(free)}, None


def build_orders(plan, s, cfg):
    sgn = nc.side_sign(plan["side"])
    buy = "BUY" if sgn > 0 else "SELL"
    sell = "SELL" if sgn > 0 else "BUY"
    tick = plan.get("tick") or nc.tick_for(s["entry"])
    buf = int(cfg.get("entry_buffer_ticks", 2))
    limit = nc.round_tick(s["entry"] + sgn * buf * tick, tick, "up" if sgn > 0 else "down")
    base = {"exchange": "NSE", "tradingsymbol": plan["symbol"], "quantity": s["qty"], "product": "MIS",
            "variety": "regular", "validity": "DAY", "tag": "nsedt"}
    entry = dict(base, role="entry", transaction_type=buy, order_type="LIMIT", price=limit)
    stop = dict(base, role="stop", after="entry fills", transaction_type=sell, order_type="SL-M",
                trigger_price=plan["stop"], market_protection=-1)
    target = dict(base, role="target", after="alerts ring the target; cancel the stop order first",
                  transaction_type=sell, order_type="LIMIT", price=plan["target"])
    risk = {"symbol": plan["symbol"], "side": plan["side"], "entry": s["entry"], "stop": plan["stop"],
            "target": plan["target"], "qty": s["qty"], "loss_at_stop": s["loss_at_stop"],
            "gain_at_target": s["gain_at_target"], "margin": s["margin"], "flat_by": plan["flat_by"],
            "reward_risk": plan["target_R"]}
    return {"made_at": nc.now_ist().isoformat(timespec="seconds"), "trade": risk, "orders": [entry, stop, target]}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--capital", type=float)
    p.add_argument("--max-loss", type=float)
    p.add_argument("--plan")
    p.add_argument("--live-price", type=float, help="size from this price instead of the plan's entry")
    p.add_argument("--write", action="store_true")
    a = p.parse_args(argv)
    cfg = nc.load_config()
    if a.capital:
        cfg["capital"] = a.capital
    if a.max_loss:
        cfg["max_loss_per_trade"] = a.max_loss
    plan = nc.load_json(a.plan or nc.tpath("plan.json"))
    if not plan:
        raise SystemExit("error: no trader/plan.json; run nse-exit first")
    if plan["side"] == "short" and not cfg["allow_short"]:
        raise SystemExit("REFUSED: shorts are off in trader/config.json")
    price = a.live_price
    if price is None:
        q = nc.price_of(plan["symbol"])
        if q and q.get("last"):
            price = max(q["last"], plan["entry"]) if plan["side"] == "long" else min(q["last"], plan["entry"])
    s, err = size(plan, cfg, price)
    if err:
        raise SystemExit("REFUSED: " + err)
    print("%s %s %d shares @ %.2f = %s  (MIS margin %s at %gx)" % (
        plan["side"].upper(), plan["symbol"], s["qty"], s["entry"], nc.inr(s["value"]), nc.inr(s["margin"]),
        cfg["mis_leverage"]))
    print("  stop %.2f -> lose %s with charges (limit %s)" % (plan["stop"], nc.inr(s["loss_at_stop"]),
                                                             nc.inr(cfg["max_loss_per_trade"])))
    print("  target %.2f -> make %s after charges" % (plan["target"], nc.inr(s["gain_at_target"])))
    print("  decided by: %s   (max-loss %d, position-cap %d, free-cash %d shares)" % (
        s["decided_by"], s["limits"]["max loss"], s["limits"]["position cap"], s["limits"]["free cash"]))
    if a.write:
        out = build_orders(plan, s, cfg)
        nc.save_json(nc.tpath("orders.json"), out)
        for i, o in enumerate(out["orders"], 1):
            px = o.get("price") or o.get("trigger_price")
            print("  %d. %-6s %s %d %s %s @ %.2f%s" % (i, o["role"], o["transaction_type"], o["quantity"],
                                                     o["tradingsymbol"], o["order_type"], px,
                                                     ("  (" + o["after"] + ")") if o.get("after") else ""))
        print("-> %s  (next: nse-risk)" % nc.tpath("orders.json"))


if __name__ == "__main__":
    main()
