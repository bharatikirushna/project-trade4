#!/usr/bin/env python3
"""check: PASS or BLOCK every order in trader/orders.json against your rules.

  python check.py
  python check.py --orders some_orders.json --now "2026-12-15 10:05"

Entries are checked against everything below. Exits (stop, target, flatten)
are never blocked by day limits: getting out always passes the sanity
checks it can. Verdicts go to trader/state/risk.json, keyed by each order's
fingerprint; nse-broker only shows an order whose exact fingerprint passed
today.
"""

import argparse
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402

ORDER_KEYS = ["exchange", "tradingsymbol", "transaction_type", "quantity", "product", "order_type", "price",
              "trigger_price", "variety", "role"]


def order_fp(o):
    return nc.fingerprint(o, ORDER_KEYS)


def broker_today(now):
    st = nc.load_json(nc.tpath("state", "broker.json"), {}) or {}
    day = now.date().isoformat()
    return [e for e in st.get("log", []) if e.get("date") == day]


def check_entry(o, trade, cfg, now, log, fps_done):
    r = []  # (ok, text)
    day = now.date()
    st, why = nc.market_status(now)
    r.append((nc.is_trading_day(day), "trading day" if nc.is_trading_day(day) else "not a trading day (%s)" % why))
    win = cfg["options"]["window"] if o["exchange"] in ("NFO", "BFO") else cfg["entry_window"]
    w0, w1 = (nc.at(day, nc.parse_hhmm(x)) for x in win)
    r.append((w0 <= now <= w1, "inside entry window %s-%s (now %s)" % (win[0], win[1], now.strftime("%H:%M"))))
    sq = nc.at(day, nc.SQUAREOFF_FNO if o["exchange"] in ("NFO", "BFO") else nc.SQUAREOFF_EQ)
    r.append((now < sq - dt.timedelta(minutes=30), "at least 30 min before Zerodha's %s square-off" % sq.strftime("%H:%M")))
    sym = o["tradingsymbol"]
    blocked = [s.upper() for s in cfg.get("blocked_symbols") or []]
    r.append((sym.upper() not in blocked, "not on your blocked list"))
    is_opt = o["exchange"] in ("NFO", "BFO")
    if is_opt:
        r.append((bool(cfg["allow_options"]), "options allowed"))
        lot = int(trade.get("lot_size") or 1)
        r.append((o["quantity"] % lot == 0, "quantity %d is whole lots of %d" % (o["quantity"], lot)))
        fz = trade.get("freeze_qty")
        if fz:
            r.append((o["quantity"] <= fz or trade.get("autoslice"), "within freeze quantity %d" % fz))
        r.append((o["transaction_type"] == "BUY", "buying options only (no option writing)"))
        r.append((o["product"] in ("MIS", "NRML"), "product %s" % o["product"]))
    else:
        r.append((o["product"] == "MIS" or (o["product"] == "CNC" and cfg["allow_cnc"]),
                  "product %s (MIS for a day trade)" % o["product"]))
        if trade.get("side") == "short":
            r.append((bool(cfg["allow_short"]) and o["product"] == "MIS", "intraday short allowed (MIS only)"))
        ban = (nc.load_json(nc.tpath("fo_ban.json"), {}) or {}).get("symbols") or []
        if sym in ban:
            r.append((True, "note: %s is in today's F&O ban (cash MIS is still allowed)" % sym))
    r.append((o["order_type"] == "LIMIT" or cfg["allow_market_orders"], "LIMIT order (market orders are off)"))
    r.append((isinstance(o["quantity"], int) and o["quantity"] > 0, "positive whole quantity"))
    # the stop and the reward:risk
    sgn = nc.side_sign(trade.get("side", "long"))
    e, s, t = trade.get("entry"), trade.get("stop"), trade.get("target")
    r.append((s is not None and (e - s) * sgn > 0, "a stop on the right side of the entry"))
    if s is not None and t is not None and (e - s) * sgn > 0:
        rr = (t - e) * sgn / ((e - s) * sgn)
        r.append((rr >= cfg["min_reward_risk"] - 1e-9, "reward:risk %.2f >= %.2f" % (rr, cfg["min_reward_risk"])))
    # loss at the stop from the worse of plan entry and the live price
    live = nc.price_of(trade.get("underlying_symbol") or sym) if not is_opt else nc.price_of(sym)
    worst = e
    if live and live.get("last") and not is_opt:
        worst = max(e, live["last"]) if sgn > 0 else min(e, live["last"])
    if is_opt:
        loss = trade.get("loss_at_stop")
    else:
        q = o["quantity"]
        buy, sell = (worst * q, s * q) if sgn > 0 else (s * q, worst * q)
        loss = q * (worst - s) * sgn + nc.trade_charges("EQ_INTRADAY", buy, sell, cfg=cfg)["total"]
    r.append((loss is not None and loss <= cfg["max_loss_per_trade"] + 1e-6,
              "loss at stop %s <= max %s%s" % (nc.inr(loss or 0), nc.inr(cfg["max_loss_per_trade"]),
                                               (" (from live %.2f)" % worst) if worst != e else "")))
    # the day
    opened = [x for x in log if x.get("role") == "entry" and x.get("status") in ("placed", "filled", "paper")]
    used = sum(x.get("risk", 0) for x in opened)
    r.append((used + (loss or 0) <= cfg["daily_loss_limit"] + 1e-6,
              "day's risk %s + this %s <= daily limit %s" % (nc.inr(used), nc.inr(loss or 0),
                                                            nc.inr(cfg["daily_loss_limit"]))))
    r.append((len(opened) < cfg["max_trades_per_day"], "trades today %d < %d" % (len(opened), cfg["max_trades_per_day"])))
    closed = [x for x in ((nc.load_json(nc.tpath("portfolio.json"), {}) or {}).get("realized") or [])
              if x.get("date") == day.isoformat()]
    streak = 0
    for x in reversed(closed):
        if x.get("net", 0) > 0:
            break
        streak += 1
    lim = int(cfg.get("max_consecutive_losses", 2))
    r.append((streak < lim, "losses in a row today %d < %d (stop for the day at %d)" % (streak, lim, lim)))
    # cash and circuits
    if not is_opt:
        margin = o["quantity"] * worst / float(cfg["mis_leverage"])
        free = cfg["capital"] * (1 - cfg["cash_buffer_pct"] / 100.0)
        r.append((margin <= free, "margin %s <= free cash %s" % (nc.inr(margin), nc.inr(free))))
    if live and live.get("upper_circuit") and live.get("lower_circuit"):
        lo, hi = live["lower_circuit"], live["upper_circuit"]
        room = (hi - worst) / worst if sgn > 0 else (worst - lo) / worst
        r.append((room > 0.01, "more than 1%% from the %s circuit (%.2f)" % ("upper" if sgn > 0 else "lower",
                                                                             hi if sgn > 0 else lo)))
    r.append((order_fp(o) not in fps_done, "not a duplicate of an order already sent today"))
    return r


def check_exit(o, cfg):
    r = [(o["quantity"] > 0, "positive quantity"),
         (o["order_type"] in ("SL-M", "SL", "LIMIT", "MARKET"), "order type %s" % o["order_type"])]
    if o["order_type"] in ("SL-M", "SL"):
        r.append((o.get("trigger_price") is not None, "has a trigger price"))
    return r


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--orders")
    p.add_argument("--now")
    a = p.parse_args(argv)
    cfg = nc.load_config()
    now = nc.now_ist(a.now)
    book = nc.load_json(a.orders or nc.tpath("orders.json"))
    if not book or not book.get("orders"):
        raise SystemExit("error: no orders; run nse-budget (or nse-banknifty) with --write first")
    trade = book.get("trade") or {}
    log = broker_today(now)
    fps_done = {x.get("fingerprint") for x in log if x.get("status") in ("placed", "filled", "paper")}
    verdicts = []
    for i, o in enumerate(book["orders"], 1):
        rules = check_entry(o, trade, cfg, now, log, fps_done) if o.get("role") == "entry" else check_exit(o, cfg)
        ok = all(x for x, _ in rules)
        v = {"index": i, "role": o.get("role"), "fingerprint": order_fp(o), "verdict": "PASS" if ok else "BLOCK",
             "reasons": [t for x, t in rules if not x], "checked": [t for _, t in rules]}
        verdicts.append(v)
        print("%d. %-8s %-5s %s %d %s %s" % (i, o.get("role"), v["verdict"], o["transaction_type"], o["quantity"],
                                            o["tradingsymbol"], o["order_type"]))
        for x, t in rules:
            print("     %s %s" % ("ok " if x else "NO ", t))
    st = {"date": now.date().isoformat(), "checked_at": now.isoformat(timespec="seconds"), "verdicts": verdicts}
    nc.save_json(nc.tpath("state", "risk.json"), st)
    entry = next((v for v in verdicts if v["role"] == "entry"), None)
    if entry:
        print("\nENTRY %s%s" % (entry["verdict"], (": " + "; ".join(entry["reasons"])) if entry["reasons"] else ""))
    print("-> %s" % nc.tpath("state", "risk.json"))
    sys.exit(0 if all(v["verdict"] == "PASS" for v in verdicts) else 2)


if __name__ == "__main__":
    main()
