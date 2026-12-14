#!/usr/bin/env python3
"""news: what could move your NSE stocks today, newest first, never twice.

  python news.py                          # every symbol in trader/watchlist.json
  python news.py --tickers RELIANCE SBIN --hours 18
  python news.py --tickers TATAMOTORS --name "Tata Motors"
  python news.py ban                      # today's F&O ban list -> trader/fo_ban.json
  python news.py --all                    # show items seen before too

Feeds, per stock:
  * NSE corporate announcements (results, board meetings, orders, deals...)
  * NSE event calendar (results / board meeting dates)
  * Google News India headlines
plus the NSE F&O ban list. Each item is tagged (results, dividend, deal,
order_win, analyst, block_deal, regulatory, management, pledge, macro...).
Times are IST. A feed that fails is reported and the rest still run.
"""

import argparse
import datetime as dt
import email.utils
import hashlib
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nsecore as nc  # noqa: E402

NSE = "https://www.nseindia.com"
BAN_URL = "https://nsearchives.nseindia.com/content/fo/fo_secban.csv"

TAGS = [
    ("results", r"financial result|quarterly result|q[1-4] ?(fy)?\d*|earnings|profit|revenue|ebitda|net loss"),
    ("board_meeting", r"board meeting|outcome of board"),
    ("dividend", r"dividend"),
    ("bonus_split", r"\bbonus\b|stock split|sub-division|split of"),
    ("buyback", r"buy ?back"),
    ("fundraise", r"\bqip\b|preferential|rights issue|fund rais|ncd|debenture|ofs\b|offer for sale"),
    ("deal", r"acqui|merger|amalgamat|demerger|stake|joint venture|\bjv\b|takeover|open offer"),
    ("order_win", r"\border\b.*(win|won|bag|receiv|secur)|bags? .*order|letter of award|\bloa\b|contract"),
    ("block_deal", r"block deal|bulk deal|block trade"),
    ("analyst", r"target price|upgrade|downgrade|rating|brokerage|buy call|sell call|initiat\w* coverage|outperform|underperform"),
    ("regulatory", r"\bsebi\b|\brbi\b|penalt|show cause|probe|investigation|raid|\bed\b|income tax|gst notice|nclt|court|\bbanned?\b"),
    ("management", r"resign|appoint|\bceo\b|\bcfo\b|\bmd\b|managing director|chairman|key managerial"),
    ("pledge", r"pledge|encumbr"),
    ("credit", r"credit rating|crisil|icra|care ratings|india ratings"),
    ("operations", r"fire|shutdown|strike|plant|production|capacity|accident|recall"),
    ("macro", r"repo rate|inflation|\bcpi\b|\bgdp\b|monetary policy|budget|fii|dii|crude"),
]


def tag(text):
    t = (text or "").lower()
    return [name for name, pat in TAGS if re.search(pat, t)]


# ------------------------------------------------------------------ parsing

def parse_google_rss(xml_bytes):
    root = ET.fromstring(xml_bytes)
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src = it.find("source")
        pub = it.findtext("pubDate")
        try:
            when = email.utils.parsedate_to_datetime(pub).astimezone(nc.IST) if pub else None
        except (TypeError, ValueError):
            when = None
        out.append({"title": title, "source": src.text if src is not None else "Google News",
                    "link": it.findtext("link"), "time": when, "feed": "news"})
    return out


def parse_nse_time(s):
    for fmt in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y"):
        try:
            return dt.datetime.strptime(s.strip(), fmt).replace(tzinfo=nc.IST)
        except (ValueError, AttributeError):
            continue
    return None


def parse_nse_announcements(obj):
    rows = obj.get("data", obj) if isinstance(obj, dict) else obj
    out = []
    for r in rows or []:
        title = (r.get("desc") or "").strip()
        detail = (r.get("attchmntText") or "").strip()
        out.append({"title": title + ((": " + detail[:220]) if detail and detail.lower() != title.lower() else ""),
                    "source": "NSE filing", "link": r.get("attchmntFile"),
                    "time": parse_nse_time(r.get("an_dt") or r.get("sort_date") or ""), "feed": "nse"})
    return out


def parse_nse_events(obj):
    rows = obj.get("data", obj) if isinstance(obj, dict) else obj
    out = []
    for r in rows or []:
        d = parse_nse_time(r.get("date") or "")
        out.append({"date": d.date() if d else None, "purpose": r.get("purpose") or r.get("bm_purpose") or "",
                    "desc": (r.get("bm_desc") or "")[:200]})
    return out


def parse_ban_csv(text):
    """NSE fo_secban.csv: a header line naming the trade date, then
    'n,SYMBOL' rows."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    day = None
    m = re.search(r"(\d{1,2}-[A-Za-z]{3}-\d{4})", lines[0]) if lines else None
    if m:
        day = dt.datetime.strptime(m.group(1).title(), "%d-%b-%Y").date().isoformat()
    syms = []
    for l in lines[1:]:
        parts = [p.strip() for p in l.split(",")]
        if len(parts) >= 2 and parts[1]:
            syms.append(parts[1].upper())
    return day, syms


# ------------------------------------------------------------------ fetching

class NSESession(object):
    """nseindia.com wants a browser-like visit (cookies) before its API."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.warm = False

    def get_json(self, path):
        hdr = {"Accept": "application/json, text/plain, */*", "Referer": NSE + "/", "Accept-Language": "en-IN,en;q=0.9"}
        if not self.warm:
            nc.http_get(NSE + "/", {"Accept": "text/html"}, opener=self.opener, timeout=20, retries=1)
            self.warm = True
            time.sleep(0.5)
        body = nc.http_get(NSE + path, hdr, opener=self.opener, timeout=20, retries=1)
        return json.loads(body.decode("utf-8"))


def google_news(query, hours):
    q = "%s when:%dh" % (query, max(1, hours)) if hours <= 48 else "%s when:%dd" % (query, hours // 24)
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": q, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
    return parse_google_rss(nc.http_get(url, {"Accept": "application/rss+xml"}))


def company_name(symbol):
    path = nc.tpath("data", "instruments_NSE.csv")
    if os.path.exists(path):
        import csv
        with open(path, encoding="utf-8-sig") as f:
            for r in csv.DictReader(f):
                if r.get("tradingsymbol") == symbol and r.get("name"):
                    return r["name"].title()
    return None


def fetch_ban():
    text = nc.http_get(BAN_URL, {"Referer": NSE + "/"}).decode("utf-8", "replace")
    day, syms = parse_ban_csv(text)
    nc.save_json(nc.tpath("fo_ban.json"), {"trade_date": day, "symbols": syms,
                                           "fetched_at": nc.now_ist().isoformat(timespec="seconds")})
    return day, syms


# ------------------------------------------------------------------ the run

def seen_state():
    return nc.load_json(nc.tpath("state", "news_seen.json"), {"ids": {}}) or {"ids": {}}


def item_id(sym, it):
    return hashlib.sha1(("%s|%s|%s" % (sym, it["feed"], it["title"][:160])).encode("utf-8")).hexdigest()[:16]


def cmd_ban(a):
    day, syms = fetch_ban()
    print("F&O ban for %s: %s" % (day, ", ".join(syms) if syms else "none"))
    print("(no new F&O positions in these; cash-market MIS is still allowed)")


def cmd_run(a):
    now = nc.now_ist(a.now)
    tickers = [t.upper() for t in (a.tickers or [])]
    if not tickers:
        wl = nc.load_json(nc.tpath("watchlist.json"), {}) or {}
        tickers = [i["symbol"] for i in wl.get("items", [])][:a.max]
    if not tickers:
        raise SystemExit("error: no tickers; pass --tickers or run nse-scanner first")
    since = now - dt.timedelta(hours=a.hours)
    st = seen_state()
    nse = NSESession()
    failures = []
    try:
        ban_day, ban = fetch_ban()
    except Exception as e:
        ban_day, ban = None, (nc.load_json(nc.tpath("fo_ban.json"), {}) or {}).get("symbols", [])
        failures.append("F&O ban list: %s" % e)
    total_new = 0
    report = {}
    for sym in tickers:
        items, events = [], []
        try:
            items += parse_nse_announcements(nse.get_json(
                "/api/corporate-announcements?index=equities&symbol=%s" % urllib.parse.quote(sym)))
        except Exception as e:
            failures.append("%s NSE announcements: %s" % (sym, e))
        try:
            events = parse_nse_events(nse.get_json("/api/event-calendar?index=equities&symbol=%s"
                                                   % urllib.parse.quote(sym)))
        except Exception as e:
            failures.append("%s NSE events: %s" % (sym, e))
        name = a.name if (a.name and len(tickers) == 1) else company_name(sym)
        query = '"%s" OR "%s share"' % (name, sym) if name else '"%s share" OR "%s stock" NSE' % (sym, sym)
        try:
            items += google_news(query, a.hours)
        except Exception as e:
            failures.append("%s Google News: %s" % (sym, e))
        fresh = []
        for it in items:
            if it["time"] and it["time"] < since:
                continue
            iid = item_id(sym, it)
            if iid in st["ids"] and not a.all:
                continue
            st["ids"][iid] = now.isoformat(timespec="seconds")
            it["tags"] = tag(it["title"])
            fresh.append(it)
        fresh.sort(key=lambda x: x["time"] or since, reverse=True)
        upcoming = [e for e in events if e["date"] and now.date() <= e["date"] <= now.date() + dt.timedelta(days=7)]
        flags = []
        if sym in ban:
            flags.append("IN F&O BAN %s" % (ban_day or ""))
        for e in upcoming:
            when = "TODAY" if e["date"] == now.date() else e["date"].strftime("%a %d %b")
            flags.append("%s: %s" % (when, e["purpose"] or "board meeting"))
        report[sym] = {"flags": flags, "items": fresh}
        total_new += len(fresh)
        print("\n== %s%s" % (sym, ("  [" + " | ".join(flags) + "]") if flags else ""))
        if not fresh:
            print("   nothing new in the last %dh" % a.hours)
        for it in fresh[:a.per]:
            t = it["time"].strftime("%d %b %H:%M") if it["time"] else "     ?     "
            print("   %s  %-11s %s%s" % (t, it["source"][:11], it["title"][:150],
                                       ("  #" + " #".join(it["tags"])) if it["tags"] else ""))
    cutoff = (now - dt.timedelta(days=10)).isoformat()
    st["ids"] = {k: v for k, v in st["ids"].items() if v >= cutoff}
    nc.save_json(nc.tpath("state", "news_seen.json"), st)
    nc.save_json(nc.tpath("news.json"), {"made_at": now.isoformat(timespec="seconds"), "hours": a.hours,
                                         "report": {k: {"flags": v["flags"], "items": [dict(i, time=i["time"].isoformat()
                                                    if i["time"] else None) for i in v["items"]]}
                                                    for k, v in report.items()}})
    print("\n%d new items for %d stocks -> %s" % (total_new, len(tickers), nc.tpath("news.json")))
    if failures:
        print("feeds that failed (the rest ran):")
        for f in failures[:12]:
            print("  - " + f)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--now")
    p.add_argument("--tickers", nargs="*")
    p.add_argument("--name", help="company name for the news search (one ticker)")
    p.add_argument("--hours", type=int, default=18)
    p.add_argument("--per", type=int, default=8, help="items shown per stock")
    p.add_argument("--max", type=int, default=15, help="stocks taken from the watchlist")
    p.add_argument("--all", action="store_true", help="include items already shown")
    p.add_argument("cmd", nargs="?", default="run", choices=["run", "ban"])
    a = p.parse_args(argv)
    (cmd_ban if a.cmd == "ban" else cmd_run)(a)


if __name__ == "__main__":
    main()
