"""nsecore: shared helpers for the NSE Day Trader skills.

One copy of this file sits in every skill folder so each skill works on its
own. Edit core/nsecore.py only, then run `python tools/sync_core.py`; the test
suite fails if any copy drifts.

What lives here:
  * India time (IST, fixed +05:30, no tz database needed on Windows)
  * the NSE calendar: 2026 trading holidays (NSE circular) and the tentative
    2027 list, session times in force from 7 Dec 2026, Zerodha MIS square-off
  * tick sizes (NSE, revised 15 Apr 2025) and tick rounding
  * Zerodha charges (zerodha.com/charges, checked 14 Dec 2026)
  * candles: one file format, readers for Kite Connect, the Kite MCP and Yahoo
  * data fetching: Kite Connect REST (your API key) or Yahoo's free .NS feed
  * the trader/ folder, config, JSON state, indicators, Indian number format

Standard library only. Python 3.8+.
"""

import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict, namedtuple
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP

CORE_VERSION = "1.0.1"


def utf8_output():
    """Headlines and company names can hold any character (the rupee sign,
    Hindi). When Claude Code reads a script's output on Windows, Python
    writes it in the old code page, which cannot encode them, and the
    script crashes. Write UTF-8, and replace anything that still fails."""
    for stream in (sys.stdout, sys.stderr):
        try:
            if (stream.encoding or "").lower().replace("-", "").replace("_", "") != "utf8":
                stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


utf8_output()

# --------------------------------------------------------------------- time

IST = dt.timezone(dt.timedelta(hours=5, minutes=30), "IST")

# Session times in force from 7 December 2026 (SEBI CAS changes, as published
# by Zerodha on 16 Oct 2026): regular cash trading 9:15-15:30 for every stock,
# closing auction 15:30-15:40, index and stock F&O until 15:45 (expiring index
# contracts stop at 15:30 on expiry day).
PREOPEN_START = dt.time(9, 0)
MARKET_OPEN = dt.time(9, 15)
MARKET_CLOSE = dt.time(15, 30)
FNO_CLOSE = dt.time(15, 45)
EXPIRY_CLOSE = dt.time(15, 30)
# Zerodha intraday auto square-off (bulletin of 11 Dec 2026). Rs 50 + GST per
# order if Zerodha has to do it for you.
SQUAREOFF_EQ = dt.time(15, 25)
SQUAREOFF_FNO = dt.time(15, 26)


def now_ist(override=None):
    """Current time in IST. `override` ("YYYY-MM-DD HH:MM") or the NSE_NOW
    environment variable pins the clock for tests and replays."""
    s = override or os.environ.get("NSE_NOW")
    if s:
        return parse_ist(s)
    return dt.datetime.now(IST)


def parse_ist(s):
    """Parse a date-time string to an aware IST datetime. Accepts
    "2026-12-11 09:15", "2026-12-11T09:15:00+05:30", "...+0530", "...Z",
    and a bare date."""
    if isinstance(s, dt.datetime):
        return s.astimezone(IST) if s.tzinfo else s.replace(tzinfo=IST)
    s = str(s).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    m = re.match(r"^(.*[T ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?)([+-]\d\d)(\d\d)$", s)
    if m:  # Kite REST writes +0530
        s = "%s%s:%s" % m.groups()
    if re.match(r"^\d{4}-\d\d-\d\d$", s):
        s += " 00:00"
    d = dt.datetime.fromisoformat(s.replace("T", " "))
    if d.tzinfo is None:
        return d.replace(tzinfo=IST)
    return d.astimezone(IST)


def parse_hhmm(s):
    h, m = str(s).strip().split(":")[:2]
    return dt.time(int(h), int(m))


def at(day, t):
    """Aware IST datetime for a date and a time."""
    return dt.datetime.combine(day, t).replace(tzinfo=IST)


# ----------------------------------------------------------------- calendar

# NSE equity / F&O trading holidays (weekdays). 2026 from the NSE circular
# (16 weekday holidays). 2027 is TENTATIVE: NSE had not published its circular
# when this was written (Dec 2026). Put the official dates in
# trader/holidays.json ({"add": {...}, "remove": [...]}) when it comes out.
HOLIDAYS = {
    "2026-01-15": "Municipal Corporation Election in Maharashtra",
    "2026-01-26": "Republic Day",
    "2026-03-03": "Holi",
    "2026-03-26": "Shri Ram Navami",
    "2026-03-31": "Shri Mahavir Jayanti",
    "2026-04-03": "Good Friday",
    "2026-04-14": "Dr. Baba Saheb Ambedkar Jayanti",
    "2026-05-01": "Maharashtra Day",
    "2026-05-28": "Bakri Id",
    "2026-06-26": "Moharram",
    "2026-09-14": "Ganesh Chaturthi",
    "2026-10-02": "Mahatma Gandhi Jayanti",
    "2026-10-20": "Dussehra",
    "2026-11-10": "Diwali Balipratipada",
    "2026-11-24": "Guru Nanak Jayanti",
    "2026-12-25": "Christmas",
    # 2027, tentative
    "2027-01-26": "Republic Day",
    "2027-03-10": "Id-ul-Fitr (tentative)",
    "2027-03-22": "Holi (tentative)",
    "2027-03-26": "Good Friday (tentative)",
    "2027-04-14": "Dr. Baba Saheb Ambedkar Jayanti (tentative)",
    "2027-04-15": "Ram Navami (tentative)",
    "2027-04-19": "Mahavir Jayanti (tentative)",
    "2027-05-17": "Bakri Id (tentative)",
    "2027-06-16": "Muharram (tentative)",
    "2027-10-29": "Diwali Laxmi Pujan (tentative)",
}
TENTATIVE_YEARS = {2027}


def holidays():
    h = dict(HOLIDAYS)
    extra = load_json(tpath("holidays.json"), {})
    for k, v in (extra.get("add") or {}).items():
        h[k] = v
    for k in extra.get("remove") or []:
        h.pop(k, None)
    return h


def is_trading_day(day):
    if isinstance(day, dt.datetime):
        day = day.astimezone(IST).date()
    if day.weekday() >= 5:
        return False
    return day.isoformat() not in holidays()


def holiday_name(day):
    return holidays().get(day.isoformat())


def next_trading_day(day, include_today=False):
    d = day if include_today else day + dt.timedelta(days=1)
    for _ in range(30):
        if is_trading_day(d):
            return d
        d += dt.timedelta(days=1)
    raise RuntimeError("no trading day within 30 days of %s" % day)


def prev_trading_day(day):
    d = day - dt.timedelta(days=1)
    for _ in range(30):
        if is_trading_day(d):
            return d
        d -= dt.timedelta(days=1)
    raise RuntimeError("no trading day within 30 days before %s" % day)


def market_status(now=None):
    """('closed'|'preopen'|'open'|'post', reason) for the cash market."""
    now = now or now_ist()
    day = now.date()
    if not is_trading_day(day):
        name = holiday_name(day)
        return "closed", ("holiday: %s" % name) if name else "weekend"
    t = now.timetz().replace(tzinfo=None)
    if t < PREOPEN_START:
        return "closed", "before pre-open (9:00)"
    if t < MARKET_OPEN:
        return "preopen", "pre-open session, orders match at 9:08"
    if t < MARKET_CLOSE:
        return "open", "regular session until 15:30"
    return "post", "after 15:30 (closing auction till 15:40, F&O till 15:45)"


def tentative_warning(day):
    if day.year in TENTATIVE_YEARS and not load_json(tpath("holidays.json"), {}).get("official_%d" % day.year):
        return ("note: the %d NSE holiday list here is tentative; add the official "
                "circular's dates to trader/holidays.json" % day.year)
    return None


# -------------------------------------------------------------------- ticks

def tick_for(price, kind="EQ"):
    """NSE tick size. kind: EQ (cash and stock futures), INDEX (index
    futures), OPT (options). Revised 15 Apr 2025; stock options below Rs 250
    moved to 0.01 on 3 Nov 2025. Prefer the instrument's own tick_size from
    Kite when you have it."""
    p = float(price)
    if kind == "INDEX":
        return 0.05 if p < 15000 else (0.10 if p <= 30000 else 0.20)
    if kind == "OPT":
        return 0.05
    if p < 250:
        return 0.01
    if p <= 1000:
        return 0.05
    if p <= 5000:
        return 0.10
    if p <= 10000:
        return 0.50
    if p <= 20000:
        return 1.00
    return 5.00


def round_tick(x, tick, mode="nearest"):
    """Round to a whole number of ticks: mode down, up or nearest."""
    d, t = Decimal(str(round(x, 8))), Decimal(str(tick))
    q = (d / t).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)  # drop float noise first
    if mode == "down":
        q = q.to_integral_value(rounding=ROUND_FLOOR)
    elif mode == "up":
        q = q.to_integral_value(rounding=ROUND_CEILING)
    else:
        q = q.to_integral_value(rounding=ROUND_HALF_UP)
    return float(q * t)


def r2(x):
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# ------------------------------------------------------------------ charges

# Zerodha, zerodha.com/charges, checked 14 Dec 2026. F&O STT rates are the
# Budget 2026-27 rates in force from 1 Apr 2026. Override any number in
# trader/config.json under "charges".
CHARGES = {
    "EQ_INTRADAY": {"brokerage_pct": 0.0003, "brokerage_cap": 20.0, "brokerage_flat": None,
                    "stt_sell": 0.00025, "txn": 0.0000307, "stamp_buy": 0.00003},
    "FUT": {"brokerage_pct": 0.0003, "brokerage_cap": 20.0, "brokerage_flat": None,
            "stt_sell": 0.0005, "txn": 0.0000183, "stamp_buy": 0.00002},
    "OPT": {"brokerage_pct": None, "brokerage_cap": None, "brokerage_flat": 20.0,
            "stt_sell": 0.0015, "txn": 0.0003553, "stamp_buy": 0.00003},
}
SEBI_PER_RUPEE = 10.0 / 1e7      # Rs 10 per crore
IPFT_PER_RUPEE = 0.01 / 1e7      # Rs 0.01 per crore
GST = 0.18


def _brokerage(c, value):
    if value <= 0:
        return 0.0
    if c.get("brokerage_flat") is not None:
        return float(c["brokerage_flat"])
    return min(value * c["brokerage_pct"], c["brokerage_cap"])


def trade_charges(kind, buy_value, sell_value, buy_orders=1, sell_orders=1, cfg=None):
    """Round-trip charges in rupees for one intraday trade. kind is
    EQ_INTRADAY, FUT or OPT (values are premium turnover for options). Each
    side is assumed to fill as `*_orders` executed orders of equal size."""
    c = dict(CHARGES[kind])
    over = ((cfg or {}).get("charges") or {}).get(kind) or {}
    c.update(over)
    brk = 0.0
    if buy_value > 0:
        brk += sum(_brokerage(c, buy_value / buy_orders) for _ in range(buy_orders))
    if sell_value > 0:
        brk += sum(_brokerage(c, sell_value / sell_orders) for _ in range(sell_orders))
    turnover = buy_value + sell_value
    stt = float(Decimal(str(sell_value * c["stt_sell"])).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    txn = turnover * c["txn"]
    sebi = turnover * SEBI_PER_RUPEE
    ipft = turnover * IPFT_PER_RUPEE
    stamp = buy_value * c["stamp_buy"]
    gst = GST * (brk + txn + sebi + ipft)
    total = brk + stt + txn + sebi + ipft + stamp + gst
    return {"brokerage": r2(brk), "stt": r2(stt), "exchange": r2(txn), "sebi": r2(sebi + ipft),
            "stamp": r2(stamp), "gst": r2(gst), "total": r2(total)}


# ------------------------------------------------------------- the folder

def tdir():
    return os.environ.get("TRADER_DIR") or os.path.join(os.getcwd(), "trader")


def tpath(*parts):
    return os.path.join(tdir(), *parts)


def read_text(path):
    """A text file in UTF-8 (with or without a BOM) or UTF-16 with a BOM.
    Windows PowerShell 5.1 writes UTF-16 for `>` and Out-File, and UTF-8
    with a BOM for -Encoding UTF8, so accept all three."""
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def load_json(path, default=None):
    try:
        return json.loads(read_text(path))
    except FileNotFoundError:
        return default
    except ValueError as e:
        raise SystemExit("error: %s is not valid JSON (%s)" % (path, e))


def save_json(path, obj):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False, default=str)
        f.write("\n")
    os.replace(tmp, path)


DEFAULT_CONFIG = {
    "capital": 100000,            # rupees in the trading account
    "max_loss_per_trade": 500,    # rupees lost at the stop, charges included
    "daily_loss_limit": 1500,     # total risk opened in a day, rupees
    "max_trades_per_day": 3,
    "min_reward_risk": 1.5,
    "cash_buffer_pct": 10,        # keep this % of capital untouched
    "max_position_pct": 100,      # cap on one position's value, % of capital
    "mis_leverage": 5,            # Zerodha equity MIS: 5x (20% margin)
    "entry_window": ["09:30", "14:30"],
    "flat_by": "15:15",           # be out well before the 15:25 square-off
    "or_minutes": 15,
    "allow_short": True,
    "allow_options": True,
    "allow_cnc": False,
    "allow_market_orders": False,
    "blocked_symbols": [],
    "min_turnover_cr": 25,        # scanner: average daily turnover, Rs crore
    "min_expectancy_r": 0.15,     # time machine: the bar a setup must clear
    "data_source": "auto",        # auto | kite | yahoo
    "paper": True,
    "max_consecutive_losses": 2,  # no new entries today after this many losses in a row
    "live_gate_min_trades": 20,   # live orders need this many closed paper trades...
    "live_gate_min_r": 0.0,       # ...averaging at least this R after charges
    # Bank Nifty option buying: the user's 15/30. Full-year test (Dec 2025 -
    # Dec 2026, Kite data, charges + 2-pt slippage): no stop/target setting of
    # the opening-range rule was profitable; see research/bnf_orb_yearly.py.
    "options": {"window": ["09:15", "10:30"], "max_lots": 2, "delta": 0.5,
                "sl_points": 15, "target_points": 30, "product": "MIS"},
}


def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    user = load_json(tpath("config.json"), {}) or {}
    for k, v in user.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            cfg[k].update(v)
        else:
            cfg[k] = v
    return cfg


def fingerprint(obj, keys=None):
    if keys:
        obj = {k: obj.get(k) for k in keys}
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


def inr(x, dec=2):
    """Indian digit grouping: 1234567.5 -> 'Rs 12,34,567.50'. ASCII 'Rs' so
    Windows consoles print it."""
    neg = x < 0
    s = ("%." + str(dec) + "f") % abs(x)
    whole, _, frac = s.partition(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head)
        whole = head + "," + tail
    out = "Rs " + whole + (("." + frac) if frac else "")
    return ("-" if neg else "") + out


def side_sign(side):
    s = (side or "long").lower()
    if s not in ("long", "short"):
        raise SystemExit("error: side must be long or short, not %r" % side)
    return 1 if s == "long" else -1


# ------------------------------------------------------------------ candles

Bar = namedtuple("Bar", "t o h l c v")   # t: aware IST datetime (bar start)

INTERVAL_MINUTES = {"minute": 1, "3minute": 3, "5minute": 5, "10minute": 10, "15minute": 15,
                    "30minute": 30, "60minute": 60, "day": 1440}


def _f(x):
    return None if x is None else float(x)


def parse_candles(obj):
    """Bars from any of: this pack's file ({"candles": [[iso,o,h,l,c,v],...]}),
    Kite Connect REST ({"data": {"candles": [...]}}), the Kite MCP
    ({"data": [{"date":..,"open":..}]} or a bare list of those), or Yahoo's
    chart JSON. Bars with a missing price are dropped."""
    if isinstance(obj, dict) and "chart" in obj:
        return _parse_yahoo(obj)
    rows = obj
    if isinstance(obj, dict):
        rows = obj.get("candles")
        if rows is None:
            data = obj.get("data")
            rows = data.get("candles") if isinstance(data, dict) else data
    out = []
    for r in rows or []:
        if isinstance(r, dict):
            t = r.get("date") or r.get("t") or r.get("time")
            vals = [r.get("open"), r.get("high"), r.get("low"), r.get("close"), r.get("volume", 0)]
        else:
            t, vals = r[0], list(r[1:6]) + [0] * (6 - len(r))
        if any(v is None for v in vals[:4]):
            continue
        out.append(Bar(parse_ist(t), float(vals[0]), float(vals[1]), float(vals[2]), float(vals[3]),
                       float(vals[4] or 0)))
    out.sort(key=lambda b: b.t)
    dedup = OrderedDict((b.t, b) for b in out)
    return list(dedup.values())


def _parse_yahoo(obj):
    res = (obj.get("chart") or {}).get("result") or []
    if not res:
        err = (obj.get("chart") or {}).get("error")
        raise ValueError("Yahoo returned no data%s" % (": %s" % err if err else ""))
    r = res[0]
    ts = r.get("timestamp") or []
    q = ((r.get("indicators") or {}).get("quote") or [{}])[0]
    out = []
    for i, t in enumerate(ts):
        o, h, l, c = (q.get(k, [None] * len(ts))[i] for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c):
            continue
        v = (q.get("volume") or [0] * len(ts))[i] or 0
        out.append(Bar(dt.datetime.fromtimestamp(t, IST), float(o), float(h), float(l), float(c), float(v)))
    return out


def candles_to_json(symbol, interval, bars, source):
    return {"symbol": symbol, "interval": interval, "source": source,
            "saved_at": now_ist().isoformat(timespec="seconds"),
            "candles": [[b.t.isoformat(timespec="seconds"), b.o, b.h, b.l, b.c, b.v] for b in bars]}


def safe_name(symbol):
    return re.sub(r"[^A-Za-z0-9&\-]+", "_", symbol.strip().upper()).strip("_")


def data_path(symbol, interval):
    return tpath("data", "%s_%s.json" % (safe_name(symbol), interval))


def save_candles(symbol, interval, bars, source, merge=True):
    path = data_path(symbol, interval)
    if merge:
        old = load_json(path)
        if old:
            m = OrderedDict((b.t, b) for b in parse_candles(old))
            for b in bars:
                m[b.t] = b
            bars = sorted(m.values(), key=lambda b: b.t)
    save_json(path, candles_to_json(symbol, interval, bars, source))
    return path, len(bars)


def load_candles(symbol, interval, required=True):
    path = data_path(symbol, interval)
    obj = load_json(path)
    if obj is None:
        if required:
            raise SystemExit(
                "error: no %s candles for %s (%s).\n  fetch them: python <nse-data>/kitedata.py fetch %s "
                "--interval %s\n  or save a Kite MCP historical result and run kitedata.py import"
                % (interval, symbol, path, symbol, interval))
        return []
    return parse_candles(obj)


def regular(bars):
    """Only bars inside the regular session 9:15-15:30."""
    return [b for b in bars if MARKET_OPEN <= b.t.timetz().replace(tzinfo=None) < MARKET_CLOSE]


def by_session(bars):
    days = OrderedDict()
    for b in regular(bars):
        days.setdefault(b.t.date(), []).append(b)
    return days


def bar_minutes(bars):
    if len(bars) < 2:
        return 5
    diffs = sorted((bars[i + 1].t - bars[i].t).total_seconds() / 60 for i in range(min(len(bars) - 1, 50)))
    return max(1, int(diffs[0]))


def bar_end(b, minutes):
    return b.t + dt.timedelta(minutes=minutes)


def opening_range(day_bars, minutes):
    """(high, low, end_datetime) of the first `minutes` of the session, or
    None if those bars are not all there yet."""
    if not day_bars:
        return None
    step = bar_minutes(day_bars)
    if minutes % step:
        raise SystemExit("error: a %d-minute opening range needs bars of %d minutes or a divisor of it, "
                         "these are %d-minute bars" % (minutes, minutes, step))
    start = at(day_bars[0].t.date(), MARKET_OPEN)
    end = start + dt.timedelta(minutes=minutes)
    inside = [b for b in day_bars if start <= b.t < end]
    if len(inside) < minutes // step:
        return None
    return max(b.h for b in inside), min(b.l for b in inside), end


# --------------------------------------------------------------- indicators

def sma(vals, n):
    return sum(vals[-n:]) / n if len(vals) >= n else None


def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    gains = losses = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        gains += max(d, 0)
        losses += max(-d, 0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(d, 0)) / n
        al = (al * (n - 1) + max(-d, 0)) / n
    if al == 0:
        return 100.0
    return 100 - 100 / (1 + ag / al)


def atr(bars, n=14):
    if len(bars) < n + 1:
        return None
    trs = [max(b.h - b.l, abs(b.h - p.c), abs(b.l - p.c)) for p, b in zip(bars, bars[1:])]
    a = sum(trs[:n]) / n
    for tr in trs[n:]:
        a = (a * (n - 1) + tr) / n
    return a


# --------------------------------------------------------------------- HTTP

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def http_get(url, headers=None, timeout=30, retries=2, opener=None):
    h = {"User-Agent": UA, "Accept": "*/*", "Accept-Encoding": "gzip"}
    h.update(headers or {})
    last = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers=h)
        try:
            op = opener.open if opener else urllib.request.urlopen
            with op(req, timeout=timeout) as r:
                body = r.read()
                if r.headers.get("Content-Encoding") == "gzip" or body[:2] == b"\x1f\x8b":
                    body = gzip.decompress(body)
                return body
        except urllib.error.HTTPError as e:
            last = e
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            detail = ""
            try:
                detail = e.read()[:300].decode("utf-8", "replace")
            except Exception:
                pass
            raise RuntimeError("HTTP %s from %s %s" % (e.code, url.split("?")[0], detail))
        except (urllib.error.URLError, OSError) as e:
            last = e
            if attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
    raise RuntimeError("could not reach %s: %s" % (url.split("?")[0], last))


# --------------------------------------------------------- Kite Connect REST

KITE_ROOT = "https://api.kite.trade"
# Days per historical request, from Kite Connect's documented limits.
KITE_CHUNK_DAYS = {"minute": 60, "3minute": 100, "5minute": 100, "10minute": 100, "15minute": 200,
                   "30minute": 200, "60minute": 400, "day": 2000}


def kite_creds():
    """API key and today's access token, from the environment only
    (KITE_API_KEY, KITE_ACCESS_TOKEN). Never from the chat."""
    k, t = os.environ.get("KITE_API_KEY"), os.environ.get("KITE_ACCESS_TOKEN")
    return (k, t) if k and t else None


def _kite_get(path, params=None):
    creds = kite_creds()
    if not creds:
        raise RuntimeError("KITE_API_KEY / KITE_ACCESS_TOKEN are not set")
    url = KITE_ROOT + path
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)
    return http_get(url, {"X-Kite-Version": "3", "Authorization": "token %s:%s" % creds})


def kite_instruments(exchange="NSE", max_age_hours=12):
    """Kite's instrument master for one exchange, cached in trader/data."""
    path = tpath("data", "instruments_%s.csv" % exchange)
    fresh = os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age_hours * 3600
    if not fresh:
        body = _kite_get("/instruments/%s" % exchange)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(body)
    with open(path, "r", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def kite_token(symbol, exchange="NSE"):
    for row in kite_instruments(exchange):
        if row.get("tradingsymbol") == symbol and row.get("exchange", exchange) == exchange:
            return int(row["instrument_token"])
    raise RuntimeError("%s:%s is not in Kite's instrument list" % (exchange, symbol))


def kite_historical(symbol, interval, start, end, exchange="NSE"):
    token = kite_token(symbol, exchange)
    step = dt.timedelta(days=KITE_CHUNK_DAYS[interval])
    bars, a = [], start
    while a < end:
        b = min(a + step, end)
        body = _kite_get("/instruments/historical/%d/%s" % (token, interval),
                         {"from": a.strftime("%Y-%m-%d %H:%M:%S"), "to": b.strftime("%Y-%m-%d %H:%M:%S")})
        bars += parse_candles(json.loads(body.decode("utf-8")))
        a = b + dt.timedelta(seconds=1)
        time.sleep(0.35)  # Kite allows 3 historical requests a second
    return parse_candles({"candles": [[x.t.isoformat(), x.o, x.h, x.l, x.c, x.v] for x in bars]})


def kite_quotes(symbols, exchange="NSE"):
    out = {}
    ids = [s if ":" in s else "%s:%s" % (exchange, s) for s in symbols]
    for i in range(0, len(ids), 500):
        body = json.loads(_kite_get("/quote", {"i": ids[i:i + 500]}).decode("utf-8"))
        for k, q in (body.get("data") or {}).items():
            out[k.split(":", 1)[1]] = quote_from_kite(q)
    return out


def quote_from_kite(q):
    """Normalise one Kite quote (REST or MCP mode=quote) to this pack's shape.
    Kite's ohlc.close is the previous session's close."""
    o = q.get("ohlc") or {}
    return {"last": q.get("last_price"), "prev_close": o.get("close"), "open": o.get("open"),
            "high": o.get("high"), "low": o.get("low"), "volume": q.get("volume"),
            "lower_circuit": q.get("lower_circuit_limit"), "upper_circuit": q.get("upper_circuit_limit"),
            "time": q.get("last_trade_time") or q.get("timestamp"), "source": "kite"}


# -------------------------------------------------------------------- Yahoo

YAHOO_INDEX = {"NIFTY 50": "^NSEI", "NIFTY": "^NSEI", "NIFTY BANK": "^NSEBANK", "BANKNIFTY": "^NSEBANK",
               "INDIA VIX": "^INDIAVIX", "NIFTY FIN SERVICE": "NIFTY_FIN_SERVICE.NS",
               "NIFTY IT": "^CNXIT", "NIFTY MIDCAP 100": "^CNXMIDCAP"}
YAHOO_INTERVAL = {"minute": "1m", "3minute": None, "5minute": "5m", "10minute": None, "15minute": "15m",
                  "30minute": "30m", "60minute": "60m", "day": "1d"}
YAHOO_MAX_DAYS = {"1m": 7, "5m": 59, "15m": 59, "30m": 59, "60m": 720, "1d": 3650}


def yahoo_symbol(symbol):
    s = symbol.strip().upper()
    return YAHOO_INDEX.get(s, s + ".NS")


def names_path():
    return tpath("data", "names.json")


def known_name(symbol):
    """Company name for an NSE symbol, from trader/data/names.json."""
    return (load_json(names_path(), {}) or {}).get(symbol.upper())


def remember_name(symbol, name):
    if not name:
        return
    cur = load_json(names_path(), {}) or {}
    if cur.get(symbol.upper()) != name:
        cur[symbol.upper()] = name
        save_json(names_path(), cur)


def _yahoo_meta_name(obj):
    try:
        meta = obj["chart"]["result"][0]["meta"]
        return meta.get("longName") or meta.get("shortName")
    except (KeyError, IndexError, TypeError):
        return None


def yahoo_name(symbol):
    """Look up a company name from Yahoo's chart metadata and remember it."""
    url = "https://query2.finance.yahoo.com/v8/finance/chart/%s?interval=1d&range=1d" % \
          urllib.parse.quote(yahoo_symbol(symbol))
    obj = json.loads(http_get(url, {"Accept": "application/json"}, retries=1).decode("utf-8"))
    name = _yahoo_meta_name(obj)
    remember_name(symbol, name)
    return name


def yahoo_chart(symbol, interval, start, end):
    yi = YAHOO_INTERVAL.get(interval)
    if not yi:
        raise RuntimeError("Yahoo has no %s bars; use 5minute, 15minute or kite" % interval)
    span = YAHOO_MAX_DAYS[yi]
    if (end - start).days > span:
        start = end - dt.timedelta(days=span)
    url = "https://query2.finance.yahoo.com/v8/finance/chart/%s?%s" % (
        urllib.parse.quote(yahoo_symbol(symbol)),
        urllib.parse.urlencode({"period1": int(start.timestamp()), "period2": int(end.timestamp()),
                                "interval": yi, "includePrePost": "false"}))
    obj = json.loads(http_get(url, {"Accept": "application/json"}).decode("utf-8"))
    bars = _parse_yahoo(obj)
    if not symbol.upper() in YAHOO_INDEX:
        try:
            remember_name(symbol, _yahoo_meta_name(obj))  # for nse-news searches
        except Exception:
            pass
    if interval == "day":  # Yahoo stamps daily bars at the open; keep the date
        bars = [Bar(at(b.t.date(), MARKET_OPEN), b.o, b.h, b.l, b.c, b.v) for b in bars]
    return bars, obj


def yahoo_quotes(symbols):
    out = {}
    for s in symbols:
        url = "https://query2.finance.yahoo.com/v8/finance/chart/%s?interval=1m&range=1d" % \
              urllib.parse.quote(yahoo_symbol(s))
        try:
            obj = json.loads(http_get(url, {"Accept": "application/json"}).decode("utf-8"))
            meta = obj["chart"]["result"][0]["meta"]
            out[s] = {"last": meta.get("regularMarketPrice"), "prev_close": meta.get("chartPreviousClose"),
                      "open": None, "high": meta.get("regularMarketDayHigh"),
                      "low": meta.get("regularMarketDayLow"), "volume": meta.get("regularMarketVolume"),
                      "lower_circuit": None, "upper_circuit": None,
                      "time": dt.datetime.fromtimestamp(meta.get("regularMarketTime", 0), IST).isoformat(),
                      "source": "yahoo (delayed)"}
        except Exception as e:  # one bad symbol must not sink the rest
            out[s] = {"error": str(e)}
        time.sleep(0.2)
    return out


# ------------------------------------------------------------------ routing

def pick_source(want=None, cfg=None):
    want = (want or (cfg or {}).get("data_source") or "auto").lower()
    if want == "auto":
        return "kite" if kite_creds() else "yahoo"
    if want == "kite" and not kite_creds():
        raise SystemExit("error: data_source is kite but KITE_API_KEY / KITE_ACCESS_TOKEN are not set. "
                         "See the nse-data skill, or use --source yahoo, or fetch through the Kite MCP.")
    return want


def fetch_candles(symbol, interval, days, source=None, exchange="NSE", end=None):
    end = end or now_ist()
    start = at((end - dt.timedelta(days=days)).date(), dt.time(0, 0))
    src = pick_source(source, load_config())
    if src == "kite":
        bars = kite_historical(symbol, interval, start, end, exchange)
    else:
        bars, _ = yahoo_chart(symbol, interval, start, end)
    if interval != "day":
        bars = regular(bars)
    return bars, src


def fetch_quotes(symbols, source=None):
    src = pick_source(source, load_config())
    q = kite_quotes(symbols) if src == "kite" else yahoo_quotes(symbols)
    return q, src


def merge_prices(quotes):
    """Merge quotes into trader/prices.json, which sizing, risk and alerts read."""
    path = tpath("prices.json")
    cur = load_json(path, {}) or {}
    cur.setdefault("quotes", {}).update({k: v for k, v in quotes.items() if "error" not in v})
    cur["updated_at"] = now_ist().isoformat(timespec="seconds")
    save_json(path, cur)
    return path


def price_of(symbol):
    q = ((load_json(tpath("prices.json"), {}) or {}).get("quotes") or {}).get(symbol)
    return q
