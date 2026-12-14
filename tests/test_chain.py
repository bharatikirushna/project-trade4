import datetime as dt
import os
import sys
import unittest

from helpers import ROOT, Workspace, load_module, synth

sys.path.insert(0, os.path.join(ROOT, "core"))
import nsecore as nc  # noqa: E402


class Scanner(Workspace):
    def test_daily_needs_data(self):
        out, code = self.run_cli("scan", "daily", ok=False)
        self.assertNotEqual(code, 0)
        self.assertIn("fetch-universe --interval day", out)

    def test_daily_breakout_found(self):
        obj = synth.make_day("UPTREND", dt.date(2026, 12, 11), seed=3, trend=0.004)
        c = obj["candles"]
        top = max(r[4] for r in c[-21:-1])
        c[-1][4] = round(top * 1.03, 2)
        c[-1][2] = max(c[-1][2], c[-1][4])
        synth.write(self.tdir, obj)
        with open(os.path.join(self.tmp, "u.txt"), "w") as f:
            f.write("UPTREND\n")
        out, _ = self.run_cli("scan", "--universe", os.path.join(self.tmp, "u.txt"), "daily", "--min-turnover", "0")
        self.assertIn("breakout_20d", out)
        self.assertEqual(self.read("watchlist.json")["items"][0]["symbol"], "UPTREND")

    def test_orb_scan(self):
        self.demo()
        with open(os.path.join(self.tmp, "u.txt"), "w") as f:
            f.write("DEMO\n")
        out, _ = self.run_cli("scan", "--universe", os.path.join(self.tmp, "u.txt"), "orb", "--at", "10:30",
                              "--date", "2026-12-11")
        self.assertIn("1 of 1 stocks", out)
        item = self.read("watchlist.json")["items"][0]
        self.assertEqual((item["symbol"], item["trigger_time"]), ("DEMO", "10:05"))
        out, _ = self.run_cli("scan", "--universe", os.path.join(self.tmp, "u.txt"), "orb", "--at", "09:50",
                              "--date", "2026-12-11")
        self.assertIn("0 of 1 stocks", out)


class Entry(Workspace):
    def test_states_through_the_day(self):
        self.demo()
        m = load_module("entry")
        bars = nc.load_candles  # noqa
        os.environ["TRADER_DIR"] = self.tdir
        try:
            b = nc.load_candles("DEMO", "5minute")
        finally:
            os.environ.pop("TRADER_DIR")
        ev = lambda t, **k: m.evaluate(b, "DEMO", nc.parse_ist("2026-12-11 " + t), **k)
        self.assertEqual(ev("09:10")["state"], "not_open")
        self.assertEqual(ev("09:25")["state"], "waiting")
        self.assertIn("forming", ev("09:25")["why"])
        r = ev("10:30")
        self.assertEqual((r["state"], r["trigger_time"], r["entry_price"]), ("triggered", "10:05", 1052.77))
        self.assertEqual(ev("14:45", window=("09:30", "09:45"))["state"], "expired")
        self.assertEqual(m.evaluate(b, "DEMO", nc.parse_ist("2026-12-12 10:00"))["state"], "not_open")

    def test_level_setup_and_short(self):
        self.demo()
        os.environ["TRADER_DIR"] = self.tdir
        try:
            b = nc.load_candles("DEMO", "5minute")
        finally:
            os.environ.pop("TRADER_DIR")
        m = load_module("entry")
        r = m.evaluate(b, "DEMO", nc.parse_ist("2026-12-11 15:00"), setup="level", level=1.0)
        self.assertEqual(r["state"], "triggered")
        r = m.evaluate(b, "DEMO", nc.parse_ist("2026-12-11 15:00"), side="short")
        self.assertIn(r["state"], ("triggered", "expired", "waiting"))

    def test_both_sides_picks_first_break(self):
        self.demo()
        os.environ["TRADER_DIR"] = self.tdir
        try:
            b = nc.load_candles("DEMO", "5minute")
        finally:
            os.environ.pop("TRADER_DIR")
        m = load_module("entry")
        kw = dict(setup="orb", or_minutes=15, level=None, volume_mult=0.0, window=("09:30", "14:30"))
        r = m.evaluate_both(b, "DEMO", nc.parse_ist("2026-12-11 10:30"), **kw)
        self.assertEqual((r["state"], r["side"], r["trigger_time"]), ("triggered", "long", "10:05"))
        self.assertEqual(r["checked_sides"], "both")
        early = m.evaluate_both(b, "DEMO", nc.parse_ist("2026-12-11 09:41"), **kw)
        self.assertEqual(early["state"], "waiting")
        self.assertIn("side needs", early["why"])
        # a session that breaks down first must come back short (-> PE)
        mirror = [nc.Bar(x.t, 2000 - x.o, 2000 - x.l, 2000 - x.h, 2000 - x.c, x.v) for x in b]
        r = m.evaluate_both(mirror, "DEMO", nc.parse_ist("2026-12-11 10:30"), **kw)
        self.assertEqual((r["state"], r["side"], r["trigger_time"]), ("triggered", "short", "10:05"))

    def test_cli_both_sides(self):
        self.demo()
        out, _ = self.run_cli("entry", "check", "DEMO", "--side", "both", now="2026-12-11 10:30")
        self.assertIn("DEMO long: TRIGGERED at 10:05", out)
        out, _ = self.run_cli("entry", "check", "DEMO", "--side", "both", now="2026-12-11 09:41")
        self.assertIn("both sides: WAITING", out)

    def test_real_reliance_session(self):
        """Kite MCP 5-minute bars for RELIANCE, 11 Dec 2026."""
        from helpers import FIX
        self.run_cli("data", "import", os.path.join(FIX, "RELIANCE_5minute_open_mcp.json"),
                     "--symbol", "RELIANCE", "--interval", "5minute")
        out, _ = self.run_cli("entry", "check", "RELIANCE", now="2026-12-11 09:58")
        self.assertIn("TRIGGERED at 09:40, close 1284.00", out)
        self.run_cli("exit", "plan", "--write")
        p = self.read("plan.json")
        self.assertEqual((p["stop"], p["target"], p["R"]), (1276.4, 1299.2, 7.6))

    def test_cli_writes_entry_json(self):
        self.demo()
        out, _ = self.run_cli("entry", "check", "DEMO", now="2026-12-11 10:30")
        self.assertIn("TRIGGERED at 10:05", out)
        self.assertEqual(self.read("entry.json")["state"], "triggered")


class Exit(Workspace):
    def setUp(self):
        super().setUp()
        self.m = load_module("exit")
        self.cfg = nc.DEFAULT_CONFIG

    def test_or_mid_two_r(self):
        p = self.m.make_plan(1052.77, "long", "or-mid", "2R", self.cfg, 1051.86, 1041.31)
        self.assertEqual((p["stop"], p["target"], p["R"]), (1046.5, 1065.3, 6.27))

    def test_short_rounds_away(self):
        p = self.m.make_plan(1000.0, "short", "price:1004.03", "2R", self.cfg)
        self.assertEqual(p["stop"], 1004.05)
        self.assertEqual(p["target"], 991.9)

    def test_refusals(self):
        with self.assertRaises(SystemExit) as c:
            self.m.make_plan(1000.0, "long", "price:1001", "2R", self.cfg)
        self.assertIn("not below", str(c.exception))
        with self.assertRaises(SystemExit):
            self.m.make_plan(1000.0, "long", "price:990", "price:995", self.cfg)
        p = self.m.make_plan(1000.0, "long", "price:999.9", "2R", self.cfg)
        self.assertTrue(any("tick" in x for x in p["problems"]))

    def test_cli_refuses_to_write_too_tight(self):
        self.run_cli("exit", "plan", "--symbol", "X", "--side", "long", "--entry", "1000", "--stop", "price:999.9")
        out, code = self.run_cli("exit", "plan", "--symbol", "X", "--side", "long", "--entry", "1000",
                                 "--stop", "price:999.9", "--write", ok=False)
        self.assertIn("REFUSED", out)
        self.assertFalse(os.path.exists(os.path.join(self.tdir, "plan.json")))


class TimeMachine(Workspace):
    def plan(self):
        self.demo()
        self.run_cli("entry", "check", "DEMO", now="2026-12-11 10:30")
        self.run_cli("exit", "plan", "--write")

    def test_repeatable_with_seed(self):
        self.plan()
        a, _ = self.run_cli("tm", "run", "--sims", "2000", "--write")
        b, _ = self.run_cli("tm", "run", "--sims", "2000")
        line = [l for l in a.splitlines() if l.startswith("Monte Carlo")][0]
        self.assertIn(line, b)
        r = self.read("timemachine.json")
        self.assertAlmostEqual(r["mc"]["target_pct"] + r["mc"]["stop_pct"] + r["mc"]["open_pct"], 100.0)
        self.assertGreater(len(r["history"]), 10)
        self.assertIn("Verdict:", a)

    def test_needs_history(self):
        synth.write(self.tdir, synth.make_5m("TINY", dt.date(2026, 12, 11), n_days=5))
        self.write({"symbol": "TINY", "side": "long", "entry": 1000, "stop": 995, "target": 1010, "R": 5,
                    "target_R": 2, "flat_by": "15:15", "date": "2026-12-11", "entry_time": "10:00",
                    "setup": "orb", "stop_method": "or-mid"}, "plan.json")
        out, code = self.run_cli("tm", "run", ok=False)
        self.assertIn("need 10+", out)

    def test_walk_gap_through_stop(self):
        m = load_module("tm")
        B = nc.Bar
        t0 = nc.parse_ist("2026-12-11 10:00")
        bars = [B(t0, 990, 991, 985, 986, 1)]
        out, px = m.walk(bars, 1000, 995, 1010, 1, t0, t0 + dt.timedelta(hours=1))
        self.assertEqual((out, px), ("stop", 990))


if __name__ == "__main__":
    unittest.main()
