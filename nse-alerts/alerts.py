#!/usr/bin/env python3
"""alerts: ring once when a price, your stop, your target or a time hits.

  python alerts.py status                            # is NSE open? next session, holidays
  python alerts.py add --from-plan                   # stop, target and flat-by from trader/plan.json
  python alerts.py add RELIANCE --above 1300
  python alerts.py add SBIN --below 1110 --note "support"
  python alerts.py add RELIANCE --pct 2              # +/-2% from the previous close
  python alerts.py add --at 15:10 --note "flatten everything"
  python alerts.py add --open-bell
  python alerts.py check                             # fetch quotes (kite/yahoo) and ring
  python alerts.py check --offline                   # use trader/prices.json (Kite MCP quotes imported)
  python alerts.py list | remove ID | clear

Each alert rings once, then stays in the list as fired.
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402

PATH = None


def path():
    return nc.tpath("alerts.json")


def load():
    return nc.load_json(path(), {"next_id": 1, "alerts": []}) or {"next_id": 1, "alerts": []}


def add(st, **kw):
    kw["id"] = st["next_id"]
    st["next_id"] += 1
    kw["fired_at"] = None
    st["alerts"].append(kw)
    return kw


def describe(x):
    k = x["kind"]
    if k in ("above", "below", "stop", "target"):
        return "%s %s %s %.2f%s" % (x["symbol"], k, {"above": ">=", "below": "<=", "stop": "hits stop",
                                                     "target": "hits target"}[k], x["level"],
                                    (" (" + x["side"] + ")") if x.get("side") else "")
    if k == "pct":
        return "%s moves %.1f%% from the previous close" % (x["symbol"], x["level"])
    if k == "time":
        return "at %s" % x["level"]
    if k == "open_bell":
        return "NSE opens (09:15)"
    return str(x)


def cmd_status(a):
    now = nc.now_ist(a.now)
    st, why = nc.market_status(now)
    print("%s IST: market %s (%s)" % (now.strftime("%a %d %b %H:%M"), st, why))
    if st == "open":
        print("session: today 09:15-15:30 (F&O to 15:45); Zerodha MIS square-off 15:25 equity, 15:26 F&O")
    else:
        nxt = nc.next_trading_day(now.date(), include_today=(nc.is_trading_day(now.date())
                                                             and now.timetz().replace(tzinfo=None) < nc.MARKET_OPEN))
        print("next session: %s, 09:15-15:30 (F&O to 15:45); Zerodha MIS square-off 15:25 equity, 15:26 F&O" %
              nxt.strftime("%a %d %b"))
    up = sorted(d for d in nc.holidays() if d >= now.date().isoformat())[:5]
    print("next holidays: " + ", ".join("%s %s" % (d, nc.holidays()[d]) for d in up))
    w = nc.tentative_warning(now.date().replace(year=now.year + (1 if now.month == 12 else 0)))
    if w:
        print(w)


def cmd_add(a):
    st = load()
    made = []
    if a.from_plan:
        plan = nc.load_json(nc.tpath("plan.json"))
        if not plan:
            raise SystemExit("error: no trader/plan.json")
        ex = plan.get("exchange", "NSE")
        made.append(add(st, kind="stop", symbol=plan["symbol"], level=plan["stop"], side=plan["side"], exchange=ex))
        made.append(add(st, kind="target", symbol=plan["symbol"], level=plan["target"], side=plan["side"], exchange=ex))
        made.append(add(st, kind="time", level=plan["flat_by"], note="flat by: close %s" % plan["symbol"],
                        date=nc.now_ist(a.now).date().isoformat()))
    if a.open_bell:
        made.append(add(st, kind="open_bell", level="09:15"))
    if a.at:
        made.append(add(st, kind="time", level=a.at, note=a.note, date=nc.now_ist(a.now).date().isoformat()))
    if a.symbol:
        s = a.symbol.upper()
        if a.above is not None:
            made.append(add(st, kind="above", symbol=s, level=a.above, note=a.note))
        if a.below is not None:
            made.append(add(st, kind="below", symbol=s, level=a.below, note=a.note))
        if a.pct is not None:
            made.append(add(st, kind="pct", symbol=s, level=a.pct, note=a.note))
    if not made:
        raise SystemExit("error: nothing to add")
    nc.save_json(path(), st)
    for x in made:
        print("added #%d: %s" % (x["id"], describe(x)))


def hit(x, q, now):
    k = x["kind"]
    if k == "time":
        return now.date().isoformat() >= x.get("date", "") and now.strftime("%H:%M") >= x["level"], None
    if k == "open_bell":
        return nc.market_status(now)[0] == "open", None
    if not q or q.get("last") is None:
        return False, "no price"
    p = q["last"]
    if k == "above":
        return p >= x["level"], p
    if k == "below":
        return p <= x["level"], p
    long_ = (x.get("side") or "long") == "long"
    if k == "stop":
        return (p <= x["level"]) if long_ else (p >= x["level"]), p
    if k == "target":
        return (p >= x["level"]) if long_ else (p <= x["level"]), p
    if k == "pct":
        pc = q.get("prev_close")
        return (pc and abs(p / pc - 1) * 100 >= x["level"]), p
    return False, None


def cmd_check(a):
    now = nc.now_ist(a.now)
    st = load()
    live = [x for x in st["alerts"] if not x["fired_at"]]
    syms = sorted({x["symbol"] for x in live if x.get("symbol")})
    ids = sorted({("%s:%s" % (x["exchange"], x["symbol"])) if x.get("exchange", "NSE") != "NSE" else x["symbol"]
                  for x in live if x.get("symbol")})
    quotes = {}
    if syms and not a.offline:
        try:
            quotes, src = nc.fetch_quotes(ids, a.source)
            nc.merge_prices(quotes)
        except SystemExit:
            raise
        except Exception as e:
            print("could not fetch quotes (%s); using trader/prices.json" % e)
    for s in syms:
        if s not in quotes or "error" in quotes.get(s, {}):
            q = nc.price_of(s)
            if q:
                quotes[s] = q
    rang = 0
    for x in live:
        ok, px = hit(x, quotes.get(x.get("symbol")), now)
        if ok:
            x["fired_at"] = now.isoformat(timespec="seconds")
            x["fired_price"] = px
            rang += 1
            print("RING #%d %s%s%s" % (x["id"], describe(x), (" @ %.2f" % px) if isinstance(px, (int, float)) else "",
                                       (" - " + x["note"]) if x.get("note") else ""))
            if x["kind"] == "stop":
                print("     your stop order at Zerodha should have triggered: check the order book")
            if x["kind"] == "target":
                print("     cancel the stop order, then exit (nse-broker flatten)")
            if x["kind"] == "time" and "flat by" in (x.get("note") or ""):
                print("     flatten now: Zerodha squares off MIS at 15:25 and charges Rs 50 + GST per order")
    nc.save_json(path(), st)
    if not rang:
        stamp = ", ".join("%s %.2f" % (s, quotes[s]["last"]) for s in syms if quotes.get(s, {}).get("last"))
        print("%s nothing hit (%d live alerts)%s" % (now.strftime("%H:%M"), len(live), ("; " + stamp) if stamp else ""))


def cmd_list(a):
    for x in load()["alerts"]:
        print("#%-3d %-6s %s%s" % (x["id"], "fired" if x["fired_at"] else "live", describe(x),
                                   (" - " + x["note"]) if x.get("note") else ""))


def cmd_remove(a):
    st = load()
    st["alerts"] = [x for x in st["alerts"] if x["id"] != a.id]
    nc.save_json(path(), st)
    print("removed #%d" % a.id)


def cmd_clear(a):
    st = load()
    st["alerts"] = [x for x in st["alerts"] if not x["fired_at"]] if not a.all else []
    nc.save_json(path(), st)
    print("cleared")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    s = sub.add_parser("add")
    s.add_argument("symbol", nargs="?")
    s.add_argument("--above", type=float)
    s.add_argument("--below", type=float)
    s.add_argument("--pct", type=float)
    s.add_argument("--at")
    s.add_argument("--open-bell", action="store_true")
    s.add_argument("--from-plan", action="store_true")
    s.add_argument("--note")
    s.set_defaults(fn=cmd_add)
    s = sub.add_parser("check")
    s.add_argument("--offline", action="store_true")
    s.add_argument("--source", choices=["auto", "kite", "yahoo"])
    s.set_defaults(fn=cmd_check)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    s = sub.add_parser("remove")
    s.add_argument("id", type=int)
    s.set_defaults(fn=cmd_remove)
    s = sub.add_parser("clear")
    s.add_argument("--all", action="store_true")
    s.set_defaults(fn=cmd_clear)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
