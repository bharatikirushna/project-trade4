#!/usr/bin/env python3
"""ticket: show orders as plain tickets, record your yes, keep the trade log.

  python ticket.py show                       # READY only if nse-risk passed this exact order today
  python ticket.py approve --index 1 --reply "yes"
  python ticket.py result --index 1 --status placed --order-id 2612150001234
  python ticket.py fill --symbol RELIANCE --side BUY --qty 79 --price 1283.40
  python ticket.py flatten --symbol RELIANCE     # build the exit ticket (MIS, by flat-by time)
  python ticket.py log
  python ticket.py pnl
  python ticket.py stats                       # paper record: win rate, avg R, drawdown, go-live gate

This script never talks to Zerodha. After `approve`, it prints the exact
arguments for the Zerodha MCP `orders` tool (mode=place). Claude makes that
call; Kite then shows its own approval form or link. With "paper": true in
trader/config.json (the default) approve records a paper trade instead and
prints nothing to send.
"""

import argparse
import datetime as dt
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402

ORDER_KEYS = ["exchange", "tradingsymbol", "transaction_type", "quantity", "product", "order_type", "price",
              "trigger_price", "variety", "role"]
MCP_FIELDS = ["exchange", "tradingsymbol", "transaction_type", "quantity", "product", "order_type", "price",
              "trigger_price", "variety", "validity", "tag", "market_protection", "autoslice"]
YES = re.compile(r"^\s*(yes|y|yes,? place it|place it|confirm|confirmed|go|go ahead|send it)\s*[.!]*\s*$", re.I)


def state():
    return nc.load_json(nc.tpath("state", "broker.json"), {"log": []}) or {"log": []}


def save_state(st):
    nc.save_json(nc.tpath("state", "broker.json"), st)


def book():
    b = nc.load_json(nc.tpath("orders.json"))
    if not b or not b.get("orders"):
        raise SystemExit("error: no trader/orders.json")
    return b


def fp(o):
    return nc.fingerprint(o, ORDER_KEYS)


def verdict_for(o, now):
    rk = nc.load_json(nc.tpath("state", "risk.json"), {}) or {}
    if rk.get("date") != now.date().isoformat():
        return None
    for v in rk.get("verdicts", []):
        if v["fingerprint"] == fp(o):
            return v
    return None


def closed_trades(paper_only=True):
    pf = nc.load_json(nc.tpath("portfolio.json"), {}) or {}
    return [r for r in pf.get("realized", []) if r.get("paper") or not paper_only]


def record_stats(rows):
    """Scorecard for closed trades, all figures after charges."""
    n = len(rows)
    if not n:
        return {"trades": 0}
    nets = [r["net"] for r in rows]
    rs = [r["net"] / r["risk"] for r in rows if r.get("risk")]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x <= 0]
    streak = worst = 0
    for x in nets:
        streak = streak + 1 if x <= 0 else 0
        worst = max(worst, streak)
    peak = cum = dd = 0.0
    for x in nets:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return {"trades": n, "win_pct": 100.0 * len(wins) / n, "avg_net": sum(nets) / n, "total_net": sum(nets),
            "avg_R": (sum(rs) / len(rs)) if rs else None, "r_trades": len(rs),
            "profit_factor": (sum(wins) / -sum(losses)) if losses and sum(losses) < 0 else None,
            "worst_losing_streak": worst, "max_drawdown": dd}


def live_gate(cfg):
    """(ok, reason): live entries need the user's paper record to clear their own bar."""
    need = int(cfg.get("live_gate_min_trades", 20))
    bar = float(cfg.get("live_gate_min_r", 0.0))
    s = record_stats(closed_trades(paper_only=True))
    if not s["trades"]:
        return need <= 0, "no closed paper trades yet; the go-live gate needs %d" % need
    if s["trades"] < need:
        return False, "only %d closed paper trades; the go-live gate needs %d" % (s["trades"], need)
    score = s["avg_R"] if s["avg_R"] is not None and s["r_trades"] >= need else None
    if score is not None and score < bar:
        return False, "paper trades average %+.2fR after charges; the gate needs %+.2fR" % (score, bar)
    if score is None and s["avg_net"] <= 0:
        return False, "paper trades average %s after charges; the gate needs a profit" % nc.inr(s["avg_net"])
    return True, "paper record clears the gate (%d trades, %s)" % (
        s["trades"], ("%+.2fR" % score) if score is not None else nc.inr(s["avg_net"]))


def mcp_args(o):
    args = {k: o[k] for k in MCP_FIELDS if o.get(k) is not None}
    args["mode"] = "place"
    return args


def describe(o, trade):
    side = "Buy" if o["transaction_type"] == "BUY" else "Sell"
    px = {"LIMIT": "limit %.2f" % o.get("price", 0), "SL-M": "stop-market, triggers at %.2f" % o.get("trigger_price", 0),
          "SL": "stop-limit, trigger %.2f limit %.2f" % (o.get("trigger_price", 0), o.get("price", 0)),
          "MARKET": "at market (protection %s)" % o.get("market_protection", "-1")}[o["order_type"]]
    s = "%s %d %s:%s, %s, %s" % (side, o["quantity"], o["exchange"], o["tradingsymbol"], o["product"], px)
    if o.get("role") == "entry" and trade:
        s += "\n     if the stop fills: lose about %s with charges; at the target: make about %s" % (
            nc.inr(trade.get("loss_at_stop", 0)), nc.inr(trade.get("gain_at_target", 0)))
        s += "\n     be flat by %s (Zerodha auto square-off %s, Rs 50 + GST per order)" % (
            trade.get("flat_by"), "15:26" if o["exchange"] in ("NFO", "BFO") else "15:25")
    if o.get("after"):
        s += "\n     place only when: %s" % o["after"]
    return s


def cmd_show(a, cfg, now):
    b = book()
    print("mode: %s" % ("PAPER (nothing goes to Zerodha)" if cfg["paper"] else "LIVE (Zerodha via the Kite MCP)"))
    for i, o in enumerate(b["orders"], 1):
        v = verdict_for(o, now)
        if v is None:
            tag = "NOT CHECKED (run nse-risk)"
        elif v["verdict"] != "PASS":
            tag = "BLOCKED: " + "; ".join(v["reasons"])
        else:
            tag = "READY"
        print("%d. [%s] %s" % (i, o.get("role"), tag))
        print("     " + describe(o, b.get("trade")))


def cmd_approve(a, cfg, now):
    b = book()
    if not 1 <= a.index <= len(b["orders"]):
        raise SystemExit("error: no order %d" % a.index)
    o = b["orders"][a.index - 1]
    v = verdict_for(o, now)
    if not v or v["verdict"] != "PASS":
        raise SystemExit("REFUSED: order %d has no PASS from nse-risk today for this exact order" % a.index)
    if not YES.match(a.reply or ""):
        st = state()
        st["log"].append({"date": now.date().isoformat(), "time": now.strftime("%H:%M:%S"), "role": o.get("role"),
                          "symbol": o["tradingsymbol"], "status": "declined", "reply": a.reply, "fingerprint": fp(o)})
        save_state(st)
        raise SystemExit("NOT APPROVED: the reply %r is not a plain yes. Nothing sent." % a.reply)
    trade = b.get("trade") or {}
    if not cfg["paper"] and o.get("role") == "entry":
        ok, why = live_gate(cfg)
        if not ok:
            raise SystemExit("REFUSED by the go-live gate: %s. Keep paper trading (\"paper\": true); "
                             "ticket.py stats shows the record." % why)
    entry = {"date": now.date().isoformat(), "time": now.strftime("%H:%M:%S"), "role": o.get("role"),
             "symbol": o["tradingsymbol"], "exchange": o["exchange"], "side": o["transaction_type"],
             "qty": o["quantity"], "reply": a.reply, "fingerprint": fp(o),
             "risk": trade.get("loss_at_stop", 0) if o.get("role") == "entry" else 0}
    st = state()
    if cfg["paper"]:
        entry["status"] = "paper"
        st["log"].append(entry)
        save_state(st)
        print("PAPER: approved and logged, nothing sent. Record the paper fill at the price you would have got:")
        print("  python ticket.py fill --symbol %s --side %s --qty %d --price <price> --paper" % (
            o["tradingsymbol"], o["transaction_type"], o["quantity"]))
        return
    entry["status"] = "approved"
    st["log"].append(entry)
    save_state(st)
    print("APPROVED by your reply %r. Call the Zerodha MCP `orders` tool with exactly:" % a.reply)
    print(json.dumps(mcp_args(o), indent=2))
    print("Kite will ask you to confirm in its own form or browser link. Then record the result:")
    print("  python ticket.py result --index %d --status placed --order-id <id>" % a.index)


def cmd_result(a, cfg, now):
    b = book()
    o = b["orders"][a.index - 1]
    st = state()
    for e in reversed(st["log"]):
        if e.get("fingerprint") == fp(o) and e.get("status") in ("approved", "paper"):
            e["status"] = a.status
            e["order_id"] = a.order_id
            e["result_at"] = now.strftime("%H:%M:%S")
            break
    else:
        raise SystemExit("error: order %d was never approved today" % a.index)
    save_state(st)
    print("order %d: %s %s" % (a.index, a.status, a.order_id or ""))
    if a.filled_qty:
        record_fill(o["tradingsymbol"], o["transaction_type"], a.filled_qty, a.filled_price, now,
                    o["exchange"], False)


def record_fill(symbol, side, qty, price, now, exchange="NSE", paper=False):
    pf = nc.load_json(nc.tpath("portfolio.json"), {}) or {}
    pos = pf.setdefault("positions", {})
    realized = pf.setdefault("realized", [])
    cfg = nc.load_config()
    signed = qty if side.upper() == "BUY" else -qty
    p = pos.get(symbol, {"qty": 0, "avg": 0.0, "exchange": exchange,
                         "leverage": 1 if exchange in ("NFO", "BFO") else cfg["mis_leverage"]})
    if p["qty"] == 0 or (p["qty"] > 0) == (signed > 0):
        tot = p["qty"] + signed
        p["avg"] = (p["avg"] * abs(p["qty"]) + price * qty) / abs(tot)
        p["qty"] = tot
    else:
        closing = min(qty, abs(p["qty"]))
        sgn = 1 if p["qty"] > 0 else -1
        gross = (price - p["avg"]) * closing * sgn
        buy, sell = (p["avg"] * closing, price * closing) if sgn > 0 else (price * closing, p["avg"] * closing)
        kind = "OPT" if exchange in ("NFO", "BFO") else "EQ_INTRADAY"
        ch = nc.trade_charges(kind, buy, sell, cfg=cfg)["total"]
        risk = None
        st = nc.load_json(nc.tpath("state", "broker.json"), {}) or {}
        for e in reversed(st.get("log", [])):
            if e.get("symbol") == symbol and e.get("role") == "entry" and e.get("risk"):
                risk = float(e["risk"]) * closing / max(int(e.get("qty") or closing), 1)
                break
        realized.append({"date": now.date().isoformat(), "time": now.strftime("%H:%M"), "symbol": symbol,
                         "qty": closing, "entry": p["avg"], "exit": price, "gross": nc.r2(gross), "charges": ch,
                         "net": nc.r2(gross - ch), "risk": nc.r2(risk) if risk else None, "paper": paper})
        p["qty"] += signed
        if p["qty"] == 0:
            p["avg"] = 0.0
        elif (p["qty"] > 0) != (sgn > 0):
            p["avg"] = price
    if p["qty"] == 0:
        pos.pop(symbol, None)
    else:
        pos[symbol] = p
    nc.save_json(nc.tpath("portfolio.json"), pf)
    print("fill: %s %d %s @ %.2f -> position %d" % (side.upper(), qty, symbol, price, p["qty"]))


def cmd_fill(a, cfg, now):
    record_fill(a.symbol.upper(), a.side, a.qty, a.price, now, a.exchange, a.paper or cfg["paper"])


def cmd_flatten(a, cfg, now):
    pf = nc.load_json(nc.tpath("portfolio.json"), {}) or {}
    p = (pf.get("positions") or {}).get(a.symbol.upper())
    if not p or not p["qty"]:
        raise SystemExit("no open position in %s" % a.symbol.upper())
    qty = a.qty or abs(p["qty"])
    o = {"role": "flatten", "exchange": p.get("exchange", "NSE"), "tradingsymbol": a.symbol.upper(),
         "transaction_type": "SELL" if p["qty"] > 0 else "BUY", "quantity": qty,
         "product": "NRML" if a.nrml else "MIS", "order_type": "MARKET", "market_protection": -1,
         "variety": "regular", "validity": "DAY", "tag": "nsedt",
         "after": "cancel the open stop order for this symbol first, so it cannot fill afterwards"}
    nc.save_json(nc.tpath("orders.json"), {"made_at": now.isoformat(timespec="seconds"), "trade": {}, "orders": [o]})
    print("flatten ticket written: %s" % describe(o, None))
    print("next: nse-risk (exits always pass the day limits), then show / approve")


def cmd_log(a, cfg, now):
    day = (a.date or now.date().isoformat())
    for e in state()["log"]:
        if e.get("date") == day:
            print("%s %-8s %-9s %-4s %5s %-14s risk %s %s" % (e["time"], e.get("role"), e.get("status"), e.get("side", ""),
                                                            e.get("qty", ""), e["symbol"], nc.inr(e.get("risk", 0)),
                                                            e.get("order_id") or ""))


def cmd_pnl(a, cfg, now):
    pf = nc.load_json(nc.tpath("portfolio.json"), {}) or {}
    day = a.date or now.date().isoformat()
    rows = [r for r in pf.get("realized", []) if r["date"] == day]
    for r in rows:
        print("%-14s %5d  %9.2f -> %9.2f  gross %s  charges %s  net %s%s" % (
            r["symbol"], r["qty"], r["entry"], r["exit"], nc.inr(r["gross"]), nc.inr(r["charges"]), nc.inr(r["net"]),
            "  (paper)" if r.get("paper") else ""))
    print("day net: %s over %d closed trades" % (nc.inr(sum(r["net"] for r in rows)), len(rows)))
    for s, p in (pf.get("positions") or {}).items():
        print("OPEN %s %d @ %.2f" % (s, p["qty"], p["avg"]))


def cmd_stats(a, cfg, now):
    s = record_stats(closed_trades(paper_only=not a.all))
    label = "all closed trades" if a.all else "closed paper trades"
    if not s["trades"]:
        print("no %s yet" % label)
    else:
        print("%s: %d   win rate %.0f%%   avg %s   total %s (after charges)" % (
            label, s["trades"], s["win_pct"], nc.inr(s["avg_net"]), nc.inr(s["total_net"])))
        if s["avg_R"] is not None:
            print("avg R %+.2f over %d trades with a known risk" % (s["avg_R"], s["r_trades"]))
        print("profit factor %s   worst losing streak %d   max drawdown %s" % (
            "%.2f" % s["profit_factor"] if s["profit_factor"] else "-", s["worst_losing_streak"],
            nc.inr(s["max_drawdown"])))
    ok, why = live_gate(cfg)
    print("go-live gate: %s (%s)" % ("OPEN" if ok else "CLOSED", why))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show").set_defaults(fn=cmd_show)
    s = sub.add_parser("stats")
    s.add_argument("--all", action="store_true", help="include live trades")
    s.set_defaults(fn=cmd_stats)
    s = sub.add_parser("approve")
    s.add_argument("--index", type=int, required=True)
    s.add_argument("--reply", required=True, help="the user's reply, word for word")
    s.set_defaults(fn=cmd_approve)
    s = sub.add_parser("result")
    s.add_argument("--index", type=int, required=True)
    s.add_argument("--status", required=True, choices=["placed", "failed", "rejected", "cancelled"])
    s.add_argument("--order-id")
    s.add_argument("--filled-qty", type=int)
    s.add_argument("--filled-price", type=float)
    s.set_defaults(fn=cmd_result)
    s = sub.add_parser("fill")
    s.add_argument("--symbol", required=True)
    s.add_argument("--side", required=True, type=str.upper, choices=["BUY", "SELL"])
    s.add_argument("--qty", type=int, required=True)
    s.add_argument("--price", type=float, required=True)
    s.add_argument("--exchange", default="NSE")
    s.add_argument("--paper", action="store_true")
    s.set_defaults(fn=cmd_fill)
    s = sub.add_parser("flatten")
    s.add_argument("--symbol", required=True)
    s.add_argument("--qty", type=int)
    s.add_argument("--nrml", action="store_true", help="the position is NRML (options carried as NRML)")
    s.set_defaults(fn=cmd_flatten)
    for name, fn in (("log", cmd_log), ("pnl", cmd_pnl)):
        s = sub.add_parser(name)
        s.add_argument("--date")
        s.set_defaults(fn=fn)
    a = p.parse_args(argv)
    a.fn(a, nc.load_config(), nc.now_ist(a.now))


if __name__ == "__main__":
    main()
