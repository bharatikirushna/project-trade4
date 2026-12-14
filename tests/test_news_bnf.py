import datetime as dt
import json
import os
import sys
import unittest

from helpers import FIX, ROOT, Workspace, load_module

sys.path.insert(0, os.path.join(ROOT, "core"))
import nsecore as nc  # noqa: E402

CHAIN = os.path.join(FIX, "banknifty_chain_mcp.json")


class NewsParsing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = load_module("news")

    def test_google_rss(self):
        with open(os.path.join(FIX, "google_news_reliance.xml"), "rb") as f:
            items = self.m.parse_google_rss(f.read())
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["time"].strftime("%d %b %H:%M"), "14 Dec 16:35")   # 11:05 GMT in IST
        self.assertIn("results", self.m.tag(items[0]["title"]))
        self.assertIn("analyst", self.m.tag(items[1]["title"]))

    def test_nse_announcements_and_events(self):
        with open(os.path.join(FIX, "nse_announcements_reliance.json")) as f:
            items = self.m.parse_nse_announcements(json.load(f))
        self.assertEqual(items[0]["time"].strftime("%H:%M"), "17:42")
        tags = self.m.tag(items[0]["title"])
        self.assertIn("board_meeting", tags)
        self.assertIn("deal", tags)
        self.assertIn("order_win", self.m.tag(items[1]["title"]))
        with open(os.path.join(FIX, "nse_events_reliance.json")) as f:
            ev = self.m.parse_nse_events(json.load(f))
        self.assertEqual(ev[0]["date"], dt.date(2026, 12, 16))

    def test_ban_csv(self):
        with open(os.path.join(FIX, "fo_secban.csv")) as f:
            day, syms = self.m.parse_ban_csv(f.read())
        self.assertEqual((day, syms), ("2026-12-15", ["SAIL", "RBLBANK"]))

    def test_nse_rss_feeds(self):
        with open(os.path.join(FIX, "nse_rss_announcements.xml"), encoding="utf-8") as f:
            items = self.m.parse_nse_rss(f.read())
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["time"].strftime("%d %b %H:%M"), "14 Dec 19:15")
        self.assertEqual(self.m.link_symbol(items[1]["link"]), "KALYANKJIL")
        self.assertEqual([i["company"] for i in self.m.rss_for("FORTIS", None, items)], ["Fortis Healthcare Limited"])
        self.assertEqual(len(self.m.rss_for("HDFCBANK", None, items)), 1)   # "HDFC Bank Limited" -> HDFCBANK
        hd = self.m.rss_for("HDFCBANK", "HDFC Bank", items)           # by name: the PDF prefix differs
        self.assertEqual(len(hd), 1)
        self.assertIn("resignation of Senior Management", hd[0]["desc"])
        self.assertNotIn("<p>", hd[0]["desc"])
        with open(os.path.join(FIX, "nse_rss_board_meetings.xml"), encoding="utf-8") as f:
            bm = self.m.parse_nse_rss(f.read())
        ev = self.m.rss_events("UNIONBANK", "Union Bank of India", bm, dt.date(2026, 12, 14))
        self.assertEqual(ev[0]["date"], dt.date(2026, 12, 16))

    def test_names_and_queries(self):
        self.assertEqual(self.m.clean_name("HDFC Bank Limited"), "HDFC Bank")
        self.assertEqual(self.m.clean_name("Reliance Industries Ltd."), "Reliance Industries")
        self.assertEqual(self.m.news_query("FORTIS", "Fortis Healthcare"), '"Fortis Healthcare"')
        self.assertNotIn("OR", self.m.news_query("FORTIS", "Fortis Healthcare"))
        self.assertEqual(self.m.news_query("HDFCBANK", None), '"HDFCBANK" NSE')

    def test_nse_session_stops_asking_once_refused(self):
        calls = []
        real = self.m.nc.http_get

        def refuse(url, *a, **k):
            calls.append(url)
            raise RuntimeError("HTTP 403 from %s Access Denied" % url)
        self.m.nc.http_get = refuse
        try:
            s = self.m.NSESession()
            with self.assertRaises(RuntimeError):
                s.get_json("/api/corporate-announcements?index=equities&symbol=SBIN")
            self.assertEqual(len(calls), 3)                 # API, filings page for cookies, API again
            self.assertNotIn("https://www.nseindia.com/", calls)   # never the home page
            with self.assertRaises(RuntimeError):
                s.get_json("/api/event-calendar?index=equities&symbol=SBIN")
            self.assertEqual(len(calls), 3)                 # blocked: no more requests
        finally:
            self.m.nc.http_get = real

    def test_bank_is_not_a_ban(self):
        self.assertNotIn("regulatory", self.m.tag("HDFC Bank shares rise"))


class BankNifty(Workspace):
    def test_expiry_rules(self):
        m = load_module("bnf")
        self.assertEqual(m.monthly_expiry(2026, 12), dt.date(2026, 12, 29))   # Kite: 2026-12-29
        self.assertEqual(m.current_expiry(dt.date(2026, 12, 30)).month, 1)
        self.assertEqual(m.symbol_for(dt.date(2026, 12, 29), 64400, "CE"), "BANKNIFTY26DEC64400CE")

    def test_pick_from_chain(self):
        out, _ = self.run_cli("bnf", "pick", "--spot", "64391.65", "--side", "long", "--chain", CHAIN)
        o = self.read("option.json")
        self.assertEqual((o["tradingsymbol"], o["lot_size"], o["freeze_qty"]), ("BANKNIFTY26DEC64400CE", 30, 601))
        self.run_cli("bnf", "pick", "--spot", "64460", "--side", "short", "--chain", CHAIN)
        self.assertEqual(self.read("option.json")["tradingsymbol"], "BANKNIFTY26DEC64500PE")

    def test_plan_refuses_then_sizes(self):
        self.run_cli("bnf", "pick", "--spot", "64391.65", "--chain", CHAIN)
        out, code = self.run_cli("bnf", "plan", "--premium", "907.8", ok=False, now="2026-12-15 09:40")
        self.assertIn("REFUSED", out)                               # 1 lot > Rs 500
        self.config(max_loss_per_trade=1500, daily_loss_limit=3000)
        self.run_cli("bnf", "plan", "--premium", "907.8", "--write", now="2026-12-15 09:40")
        b = self.read("orders.json")
        self.assertEqual((b["trade"]["lots"], b["trade"]["qty"]), (1, 30))   # 25-pt stop: 2 lots > Rs 1,500
        self.assertEqual((b["trade"]["stop"], b["trade"]["target"]), (882.8, 957.8))
        self.assertEqual(b["orders"][1]["order_type"], "SL")       # no SL-M for options at Zerodha
        self.assertLess(b["orders"][1]["price"], b["orders"][1]["trigger_price"])
        out, code = self.run_cli("risk", now="2026-12-15 09:40")
        self.assertIn("ENTRY PASS", out)
        out, code = self.run_cli("risk", now="2026-12-15 11:00", ok=False)
        self.assertIn("09:15-10:30", out)

    def test_option_selling_blocked(self):
        self.config(max_loss_per_trade=1500)
        self.run_cli("bnf", "pick", "--spot", "64391.65", "--chain", CHAIN)
        self.run_cli("bnf", "plan", "--premium", "907.8", "--write", now="2026-12-15 09:40")
        b = self.read("orders.json")
        b["orders"][0]["transaction_type"] = "SELL"
        self.write(b, "orders.json")
        out, code = self.run_cli("risk", now="2026-12-15 09:40", ok=False)
        self.assertIn("NO  buying options only", out)

    def test_replay_plan(self):
        self.run_cli("bnf", "pick", "--spot", "64391.65", "--chain", CHAIN)
        self.run_cli("bnf", "replay-plan", "--write")
        p = self.read("plan_index.json")
        self.assertEqual((p["symbol"], p["R"], p["target_R"]), ("NIFTY BANK", 50.0, 2.0))


if __name__ == "__main__":
    unittest.main()
