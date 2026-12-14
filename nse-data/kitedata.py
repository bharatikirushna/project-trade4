#!/usr/bin/env python3
"""kitedata: get NSE candles and quotes into trader/data for the other skills.

  python kitedata.py status
  python kitedata.py fetch RELIANCE SBIN --interval 5minute --days 60
  python kitedata.py fetch "NIFTY BANK" --interval 5minute --days 60
  python kitedata.py fetch-universe --interval day --days 120
  python kitedata.py fetch-universe --interval 5minute --days 1
  python kitedata.py quotes RELIANCE SBIN
  python kitedata.py import mcp_result.json --symbol RELIANCE --interval 5minute
  python kitedata.py import-quotes mcp_quote.json
  python kitedata.py universe [--from names.txt]

Sources: --source kite (Kite Connect REST, needs KITE_API_KEY and
KITE_ACCESS_TOKEN in the environment), --source yahoo (free, delayed, .NS
symbols), or auto (kite when the keys are set). Results from the Kite MCP
come in through `import`.
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
INDEXES = {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50", "NIFTYFPI"}
INDEX_PREFIXES = ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "SENSEX", "BANKEX")


def is_index_name(name):
    """Index futures share the NFO segment with stock futures; keep them out
    of a stock universe."""
    n = (name or "").upper()
    return n in INDEXES or n.startswith(INDEX_PREFIXES)


def universe_symbols(path=None):
    """The scan universe: trader/universe.json if you made one, else the F&O
    stock list shipped with this skill."""
    for p in [path, nc.tpath("universe.json"), os.path.join(HERE, "fno_universe.json")]:
        if p and os.path.exists(p):
            if p.endswith(".txt"):
                return [s.strip().upper() for s in nc.read_text(p).splitlines()
                        if s.strip() and not s.startswith("#")], p
            obj = nc.load_json(p)
            return list(obj["symbols"] if isinstance(obj, dict) else obj), p
    raise SystemExit("error: no universe file")


def cmd_status(a):
    now = nc.now_ist(a.now)
    st, why = nc.market_status(now)
    print("now        %s IST" % now.strftime("%a %d %b %Y %H:%M"))
    print("market     %s (%s)" % (st, why))
    nxt = nc.next_trading_day(now.date(), include_today=(st in ("closed", "preopen") and nc.is_trading_day(now.date())))
    print("next open  %s 09:15" % nxt.strftime("%a %d %b %Y"))
    w = nc.tentative_warning(now.date())
    if w:
        print(w)
    print("kite keys  %s" % ("set (Kite Connect REST)" if nc.kite_creds() else
                             "not set -> auto uses Yahoo (free, delayed)"))
    d = nc.tpath("data")
    files = sorted(f for f in os.listdir(d) if f.endswith(".json")) if os.path.isdir(d) else []
    print("data       %d candle files in %s" % (len(files), d))
    for f in files[:40]:
        obj = nc.load_json(os.path.join(d, f)) or {}
        c = obj.get("candles") or []
        last = c[-1][0] if c else "-"
        print("  %-28s %6d bars, last %s, %s" % (f, len(c), last, obj.get("source", "?")))
    if len(files) > 40:
        print("  ... and %d more" % (len(files) - 40))


def _fetch_many(symbols, interval, days, source, quiet=False):
    ok, bad = 0, []
    src_used = None
    for i, s in enumerate(symbols, 1):
        try:
            bars, src_used = nc.fetch_candles(s, interval, days, source)
            if not bars:
                raise RuntimeError("no bars returned")
            path, n = nc.save_candles(s, interval, bars, src_used)
            ok += 1
            if not quiet:
                print("%-14s %5d bars  %s -> %s  (%s)" % (s, len(bars), bars[0].t.strftime("%d %b"),
                                                        bars[-1].t.strftime("%d %b %H:%M"), src_used))
        except Exception as e:
            bad.append((s, str(e)))
            if not quiet:
                print("%-14s FAILED  %s" % (s, e))
        if quiet and i % 25 == 0:
            print("  %d/%d done" % (i, len(symbols)))
        if src_used == "yahoo":
            time.sleep(0.25)
    return ok, bad, src_used


def cmd_fetch(a):
    ok, bad, src = _fetch_many([s.upper() for s in a.symbols], a.interval, a.days, a.source)
    if bad and not ok:
        sys.exit(1)


def cmd_fetch_universe(a):
    syms, p = universe_symbols(a.universe)
    if a.limit:
        syms = syms[:a.limit]
    print("fetching %s for %d symbols from %s" % (a.interval, len(syms), os.path.basename(p)))
    ok, bad, src = _fetch_many(syms, a.interval, a.days, a.source, quiet=True)
    print("done: %d saved, %d failed (source: %s)" % (ok, len(bad), src))
    for s, e in bad[:15]:
        print("  %s: %s" % (s, e))


def cmd_quotes(a):
    q, src = nc.fetch_quotes([s.upper() for s in a.symbols], a.source)
    path = nc.merge_prices(q)
    for s, v in q.items():
        if "error" in v:
            print("%-12s error: %s" % (s, v["error"]))
            continue
        chg = ""
        if v.get("last") and v.get("prev_close"):
            chg = "%+.2f%%" % ((v["last"] / v["prev_close"] - 1) * 100)
        print("%-12s %10s  %8s  prev %s  (%s)" % (s, v.get("last"), chg, v.get("prev_close"), v.get("source")))
    print("-> %s" % path)


def cmd_import(a):
    """Bring a Kite MCP result (market mode=historical), a Kite REST body or
    a Yahoo chart JSON into the standard candle file."""
    obj = json.loads(nc.read_text(a.file))
    if isinstance(obj, list) and obj and isinstance(obj[0], dict) and obj[0].get("type") == "text":
        obj = json.loads(obj[0]["text"])  # a saved MCP tool-result envelope
    bars = nc.parse_candles(obj)
    if a.interval != "day":
        bars = nc.regular(bars)
    if not bars:
        raise SystemExit("error: no candles in %s" % a.file)
    path, n = nc.save_candles(a.symbol.upper(), a.interval, bars, a.source_label)
    print("imported %d bars for %s (%s -> %s); file now has %d -> %s" % (
        len(bars), a.symbol.upper(), bars[0].t.strftime("%d %b %H:%M"), bars[-1].t.strftime("%d %b %H:%M"), n, path))


def cmd_import_quotes(a):
    obj = json.loads(nc.read_text(a.file))
    if isinstance(obj, list) and obj and isinstance(obj[0], dict) and obj[0].get("type") == "text":
        obj = json.loads(obj[0]["text"])
    data = obj.get("data", obj)
    q = {k.split(":", 1)[-1]: nc.quote_from_kite(v) for k, v in data.items() if isinstance(v, dict)}
    print("imported %d quotes -> %s" % (len(q), nc.merge_prices(q)))


def cmd_universe(a):
    if a.source == "kite" or (a.source == "auto" and nc.kite_creds() and not a.from_file):
        rows = nc.kite_instruments("NFO")
        equities = {r["tradingsymbol"] for r in nc.kite_instruments("NSE")
                    if r.get("instrument_type") == "EQ" and r.get("segment") == "NSE"}
        names = sorted({r["name"] for r in rows if r.get("segment") == "NFO-FUT"
                        and not is_index_name(r["name"]) and r["name"] in equities})
        src = "Kite Connect instrument master (NFO stock futures that trade as NSE equities)"
    elif a.from_file:
        if a.from_file.endswith(".txt"):
            names = sorted({s.strip().upper() for s in nc.read_text(a.from_file).splitlines()
                            if s.strip() and not s.startswith("#")})
            src = a.from_file
        else:
            obj = nc.load_json(a.from_file)
            if isinstance(obj, list) and obj and obj[0].get("type") == "text":
                obj = json.loads(obj[0]["text"])
            rows = obj.get("data", obj) if isinstance(obj, dict) else obj
            names = sorted({r["name"] for r in rows if r.get("segment") == "NFO-FUT"
                            and not is_index_name(r["name"])})
            src = "Kite MCP search result"
    else:
        syms, p = universe_symbols(os.path.join(HERE, "fno_universe.json"))
        print("using the shipped F&O list (%d stocks, %s). Set Kite keys or pass --from to refresh."
              % (len(syms), nc.load_json(p).get("as_of")))
        return
    out = {"source": src, "as_of": nc.now_ist().date().isoformat(), "symbols": names}
    nc.save_json(nc.tpath("universe.json"), out)
    print("%d symbols -> %s" % (len(names), nc.tpath("universe.json")))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now", help="pin the clock, 'YYYY-MM-DD HH:MM' IST")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("status")
    s.set_defaults(fn=cmd_status)

    for name, fn in (("fetch", cmd_fetch), ("fetch-universe", cmd_fetch_universe)):
        s = sub.add_parser(name)
        if name == "fetch":
            s.add_argument("symbols", nargs="+")
        else:
            s.add_argument("--universe")
            s.add_argument("--limit", type=int)
        s.add_argument("--interval", default="5minute", choices=sorted(nc.INTERVAL_MINUTES))
        s.add_argument("--days", type=int, default=60)
        s.add_argument("--source", default=None, choices=["auto", "kite", "yahoo"])
        s.set_defaults(fn=fn)

    s = sub.add_parser("quotes")
    s.add_argument("symbols", nargs="+")
    s.add_argument("--source", default=None, choices=["auto", "kite", "yahoo"])
    s.set_defaults(fn=cmd_quotes)

    s = sub.add_parser("import")
    s.add_argument("file")
    s.add_argument("--symbol", required=True)
    s.add_argument("--interval", required=True, choices=sorted(nc.INTERVAL_MINUTES))
    s.add_argument("--source-label", default="kite-mcp")
    s.set_defaults(fn=cmd_import)

    s = sub.add_parser("import-quotes")
    s.add_argument("file")
    s.set_defaults(fn=cmd_import_quotes)

    s = sub.add_parser("universe")
    s.add_argument("--from", dest="from_file")
    s.add_argument("--source", default="auto", choices=["auto", "kite"])
    s.set_defaults(fn=cmd_universe)

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
