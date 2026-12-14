import datetime as dt
import filecmp
import json
import os
import sys
import unittest

from helpers import FIX, ROOT, Workspace

sys.path.insert(0, os.path.join(ROOT, "core"))
import nsecore as nc  # noqa: E402


class Calendar(unittest.TestCase):
    def test_2026_holidays_and_weekends(self):
        self.assertFalse(nc.is_trading_day(dt.date(2026, 12, 25)))   # Christmas, Friday
        self.assertFalse(nc.is_trading_day(dt.date(2026, 11, 24)))   # Guru Nanak Jayanti
        self.assertFalse(nc.is_trading_day(dt.date(2026, 12, 12)))   # Saturday
        self.assertTrue(nc.is_trading_day(dt.date(2026, 12, 14)))
        self.assertEqual(sum(1 for d in nc.HOLIDAYS if d.startswith("2026")), 16)

    def test_market_status_times(self):
        self.assertEqual(nc.market_status(nc.parse_ist("2026-12-15 09:05"))[0], "preopen")
        self.assertEqual(nc.market_status(nc.parse_ist("2026-12-15 09:15"))[0], "open")
        self.assertEqual(nc.market_status(nc.parse_ist("2026-12-15 15:29"))[0], "open")
        self.assertEqual(nc.market_status(nc.parse_ist("2026-12-15 15:30"))[0], "post")
        self.assertEqual(nc.next_trading_day(dt.date(2026, 12, 24)), dt.date(2026, 12, 28))

    def test_parse_ist_formats(self):
        a = nc.parse_ist("2026-12-11T09:15:00+05:30")
        self.assertEqual(a, nc.parse_ist("2026-12-11T09:15:00+0530"))
        self.assertEqual(a, nc.parse_ist("2026-12-11 03:45:00Z"))
        self.assertEqual(a, nc.parse_ist("2026-12-11 09:15"))


class Ticks(unittest.TestCase):
    def test_nse_tick_table(self):
        self.assertEqual(nc.tick_for(240), 0.01)
        self.assertEqual(nc.tick_for(800), 0.05)
        self.assertEqual(nc.tick_for(1283.7), 0.10)
        self.assertEqual(nc.tick_for(6000), 0.50)
        self.assertEqual(nc.tick_for(64391, "INDEX"), 0.20)
        self.assertEqual(nc.round_tick(1283.27, 0.1, "down"), 1283.2)
        self.assertEqual(nc.round_tick(1283.21, 0.1, "up"), 1283.3)
        self.assertEqual(nc.round_tick(907.83, 0.05), 907.85)


class Charges(unittest.TestCase):
    def test_equity_intraday_matches_zerodha_formula(self):
        c = nc.trade_charges("EQ_INTRADAY", 100000, 101000)
        self.assertEqual(c["brokerage"], 40.0)   # 0.03% capped at Rs 20 per order
        self.assertEqual(c["stt"], 25.0)         # 0.025% of the sell, rounded to the rupee
        self.assertEqual(c["exchange"], 6.17)    # 0.00307% of turnover
        self.assertEqual(c["stamp"], 3.0)        # 0.003% of the buy
        self.assertEqual(c["total"], 82.72)

    def test_small_order_brokerage_is_pct(self):
        c = nc.trade_charges("EQ_INTRADAY", 10000, 10000)
        self.assertEqual(c["brokerage"], 6.0)

    def test_options_flat_brokerage_and_stt(self):
        c = nc.trade_charges("OPT", 54468, 56268)
        self.assertEqual(c["brokerage"], 40.0)
        self.assertEqual(c["stt"], 84.0)         # 0.15% of the sell premium (from 1 Apr 2026)


class Candles(unittest.TestCase):
    def test_mcp_format(self):
        with open(os.path.join(FIX, "RELIANCE_15minute_mcp.json")) as f:
            bars = nc.parse_candles(json.load(f))
        self.assertEqual(len(bars), 25)
        self.assertEqual(bars[0].t.strftime("%H:%M"), "09:15")
        self.assertEqual((bars[0].o, bars[0].h, bars[0].l, bars[0].c), (1274.0, 1283.9, 1269.0, 1279.4))

    def test_kite_rest_and_yahoo_formats(self):
        rest = {"status": "success", "data": {"candles": [["2026-12-11T09:15:00+0530", 1, 2, 0.5, 1.5, 10]]}}
        self.assertEqual(nc.parse_candles(rest)[0].t, nc.parse_ist("2026-12-11 09:15"))
        ts = int(nc.parse_ist("2026-12-11 09:15").timestamp())
        y = {"chart": {"result": [{"timestamp": [ts, ts + 300], "indicators": {"quote": [
            {"open": [1, None], "high": [2, 3], "low": [0.5, 1], "close": [1.5, 2], "volume": [10, 20]}]}}]}}
        bars = nc.parse_candles(y)
        self.assertEqual(len(bars), 1)            # the bar with a missing open is dropped
        self.assertEqual(bars[0].t.strftime("%H:%M"), "09:15")

    def test_opening_range(self):
        with open(os.path.join(FIX, "RELIANCE_5minute_open_mcp.json")) as f:
            bars = nc.parse_candles(json.load(f))
        hi, lo, end = nc.opening_range(bars, 15)
        self.assertEqual((hi, lo, end.strftime("%H:%M")), (1283.9, 1269.0, "09:30"))
        self.assertIsNone(nc.opening_range(bars[:2], 15))

    def test_indicators(self):
        self.assertEqual(nc.rsi([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16], 14), 100.0)
        self.assertEqual(nc.sma([1, 2, 3, 4], 2), 3.5)


class Output(unittest.TestCase):
    def test_rupee_sign_on_a_windows_code_page(self):
        """Claude Code on Windows reads script output through a pipe in cp1252."""
        import io
        buf = io.BytesIO()
        fake = io.TextIOWrapper(buf, encoding="cp1252")
        real = sys.stdout
        sys.stdout = fake
        try:
            nc.utf8_output()
            print("HDFC Bank target \u20b9 1,050 \u0939\u093f\u0902\u0926\u0940")
            sys.stdout.flush()
        finally:
            sys.stdout = real
        self.assertIn("\u20b9".encode("utf-8"), buf.getvalue())


class Money(unittest.TestCase):
    def test_indian_grouping(self):
        self.assertEqual(nc.inr(1234567.5), "Rs 12,34,567.50")
        self.assertEqual(nc.inr(999), "Rs 999.00")
        self.assertEqual(nc.inr(-54468), "-Rs 54,468.00")


class DataCli(Workspace):
    def test_import_mcp_result_and_status(self):
        out, _ = self.run_cli("data", "import", os.path.join(FIX, "RELIANCE_15minute_mcp.json"),
                              "--symbol", "RELIANCE", "--interval", "15minute")
        self.assertIn("imported 25 bars", out)
        out, _ = self.run_cli("data", "status", now="2026-12-14 19:50")
        self.assertIn("market     post", out)
        self.assertIn("RELIANCE_15minute.json", out)
        self.assertIn("Yahoo", out)

    def test_import_quotes(self):
        q = {"data": {"NSE:RELIANCE": {"last_price": 1283.7, "ohlc": {"open": 1285.5, "high": 1294.1, "low": 1276.8,
                                                                         "close": 1284.7},
                                        "lower_circuit_limit": 1155.4, "upper_circuit_limit": 1412, "volume": 8438357}}}
        self.write(q, "q.json")
        self.run_cli("data", "import-quotes", os.path.join(self.tdir, "q.json"))
        p = self.read("prices.json")["quotes"]["RELIANCE"]
        self.assertEqual((p["last"], p["prev_close"], p["upper_circuit"]), (1283.7, 1284.7, 1412))

    def test_config_written_by_powershell_51(self):
        """Windows PowerShell 5.1 writes UTF-8 with a byte-order mark."""
        with open(os.path.join(self.tdir, "config.json"), "wb") as f:
            f.write(b"\xef\xbb\xbf" + json.dumps({"max_loss_per_trade": 1500}).encode("utf-8"))
        out, _ = self.run_cli("data", "status", now="2026-12-15 10:00")
        self.assertIn("market     open", out)
        sys.path.insert(0, os.path.join(ROOT, "core"))
        os.environ["TRADER_DIR"] = self.tdir
        try:
            self.assertEqual(nc.load_config()["max_loss_per_trade"], 1500)
        finally:
            os.environ.pop("TRADER_DIR")

    def test_config_written_with_powershell_redirect(self):
        """`'{...}' > trader\\config.json` in PowerShell 5.1 writes UTF-16."""
        with open(os.path.join(self.tdir, "config.json"), "wb") as f:
            f.write(json.dumps({"max_loss_per_trade": 1500}).encode("utf-16"))
        with open(os.path.join(self.tmp, "u.txt"), "wb") as f:
            f.write("RELIANCE\r\nSBIN\r\n".encode("utf-16"))
        os.environ["TRADER_DIR"] = self.tdir
        try:
            self.assertEqual(nc.load_config()["max_loss_per_trade"], 1500)
            self.assertEqual(nc.read_text(os.path.join(self.tmp, "u.txt")).split(), ["RELIANCE", "SBIN"])
        finally:
            os.environ.pop("TRADER_DIR")

    def test_shipped_universe(self):
        with open(os.path.join(ROOT, "nse-data", "fno_universe.json")) as f:
            u = json.load(f)
        self.assertGreater(len(u["symbols"]), 150)
        self.assertIn("RELIANCE", u["symbols"])
        self.assertNotIn("BANKNIFTY", u["symbols"])
        self.assertFalse([s for s in u["symbols"] if s.startswith("NIFTY")], "index futures in the stock list")
        sys.path.insert(0, os.path.join(ROOT, "nse-data"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("kd", os.path.join(ROOT, "nse-data", "kitedata.py"))
        kd = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(kd)
        self.assertTrue(kd.is_index_name("NIFTYFPI") and kd.is_index_name("SENSEX50"))
        self.assertFalse(kd.is_index_name("RELIANCE"))


class Repo(unittest.TestCase):
    def test_core_copies_identical(self):
        src = os.path.join(ROOT, "core", "nsecore.py")
        skills = [d for d in os.listdir(ROOT) if d.startswith("nse-")]
        self.assertEqual(len(skills), 11)
        for d in skills:
            self.assertTrue(filecmp.cmp(src, os.path.join(ROOT, d, "nsecore.py"), shallow=False),
                            "%s/nsecore.py drifted; run tools/sync_core.py" % d)

    def test_every_skill_has_frontmatter(self):
        for d in os.listdir(ROOT):
            if not d.startswith("nse-"):
                continue
            with open(os.path.join(ROOT, d, "SKILL.md"), encoding="utf-8") as f:
                text = f.read()
            self.assertTrue(text.startswith("---\nname: %s\n" % d), d)
            self.assertIn("description:", text.split("---")[1])


if __name__ == "__main__":
    unittest.main()
