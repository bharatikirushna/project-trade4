"""Deterministic synthetic NSE 5-minute and daily candles for offline tests."""
import datetime as dt, json, os, random, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "core"))
import nsecore as nc

def sessions_before(day, n):
    out, d = [], day
    while len(out) < n:
        d = nc.prev_trading_day(d)
        out.append(d)
    return sorted(out)

def make_5m(symbol, last_day, n_days=61, start=1000.0, seed=1, vol=0.0018, drift=0.0):
    rng = random.Random(seed)
    days = sessions_before(last_day, n_days - 1) + [last_day]
    rows, p = [], start
    for d in days:
        p *= 1 + rng.gauss(0, 0.006)
        t = nc.at(d, nc.MARKET_OPEN)
        for i in range(75):
            o = p
            c = o * (1 + rng.gauss(drift, vol * (1.8 if i < 6 else 1.0)))
            h = max(o, c) * (1 + abs(rng.gauss(0, vol / 2)))
            l = min(o, c) * (1 - abs(rng.gauss(0, vol / 2)))
            v = int(rng.uniform(5e4, 2e5) * (3 if i < 3 else 1))
            rows.append([(t + dt.timedelta(minutes=5 * i)).isoformat(), round(o, 2), round(h, 2), round(l, 2), round(c, 2), v])
            p = c
    return {"symbol": symbol, "interval": "5minute", "source": "synthetic", "candles": rows}

def make_day(symbol, last_day, n=120, start=1000.0, seed=2, trend=0.0):
    rng = random.Random(seed)
    days = sessions_before(last_day, n - 1) + [last_day]
    rows, p = [], start
    for d in days:
        o = p
        c = o * (1 + rng.gauss(trend, 0.015))
        h = max(o, c) * (1 + abs(rng.gauss(0, 0.006)))
        l = min(o, c) * (1 - abs(rng.gauss(0, 0.006)))
        rows.append([nc.at(d, nc.MARKET_OPEN).isoformat(), round(o, 2), round(h, 2), round(l, 2), round(c, 2), int(rng.uniform(2e6, 6e6))])
        p = c
    return {"symbol": symbol, "interval": "day", "source": "synthetic", "candles": rows}

def write(tdir, obj):
    os.makedirs(os.path.join(tdir, "data"), exist_ok=True)
    with open(os.path.join(tdir, "data", "%s_%s.json" % (nc.safe_name(obj["symbol"]), obj["interval"])), "w") as f:
        json.dump(obj, f)
