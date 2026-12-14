import json
import os
import unittest

from helpers import FIX, Workspace

NOW = "2026-12-11 10:06"


class Chain(Workspace):
    def ready(self, **cfg):
        self.demo()
        if cfg:
            self.config(**cfg)
        self.run_cli("entry", "check", "DEMO", now="2026-12-11 10:30")
        self.run_cli("exit", "plan", "--write")

    def test_size_respects_max_loss_with_charges(self):
        self.ready()
        out, _ = self.run_cli("size", "--write", now=NOW)
        b = self.read("orders.json")
        self.assertEqual(b["trade"]["qty"], 68)                 # 79 by price alone; charges cut it
        self.assertLessEqual(b["trade"]["loss_at_stop"], 500)
        roles = [o["role"] for o in b["orders"]]
        self.assertEqual(roles, ["entry", "stop", "target"])
        self.assertEqual(b["orders"][1]["order_type"], "SL-M")
        self.assertEqual(b["orders"][0]["product"], "MIS")

    def test_size_refuses_wide_stop(self):
        self.ready(max_loss_per_trade=5)
        out, code = self.run_cli("size", ok=False)
        self.assertIn("REFUSED", out)

    def test_size_free_cash_limit(self):
        self.ready(capital=10000, max_loss_per_trade=5000)
        self.run_cli("size", "--write", now=NOW)
        t = self.read("orders.json")["trade"]
        self.assertLessEqual(t["margin"], 9000)                 # 10% buffer

    def test_risk_pass_then_blocks(self):
        self.ready()
        self.run_cli("size", "--write", now=NOW)
        out, code = self.run_cli("risk", now=NOW)
        self.assertEqual(code, 0)
        self.assertIn("ENTRY PASS", out)
        out, code = self.run_cli("risk", now="2026-12-11 14:45", ok=False)
        self.assertEqual(code, 2)
        self.assertIn("entry window", out)
        out, code = self.run_cli("risk", now="2026-12-12 10:00", ok=False)
        self.assertIn("not a trading day", out)
        self.config(blocked_symbols=["DEMO"])
        out, code = self.run_cli("risk", now=NOW, ok=False)
        self.assertIn("NO  not on your blocked list", out)

    def test_risk_blocks_live_price_beyond_max_loss(self):
        self.ready()
        self.run_cli("size", "--write", now=NOW)
        self.write({"quotes": {"DEMO": {"last": 1060.0, "upper_circuit": 1150, "lower_circuit": 940}}}, "prices.json")
        out, code = self.run_cli("risk", now=NOW, ok=False)
        self.assertIn("from live 1060.00", out)
        self.assertEqual(code, 2)

    def test_broker_paper_flow_and_yes_matching(self):
        self.ready()
        self.run_cli("size", "--write", now=NOW)
        self.run_cli("risk", now=NOW)
        out, _ = self.run_cli("ticket", "show", now=NOW)
        self.assertIn("[entry] READY", out)
        out, code = self.run_cli("ticket", "approve", "--index", "1", "--reply", "yes but smaller", now=NOW, ok=False)
        self.assertIn("NOT APPROVED", out)
        out, _ = self.run_cli("ticket", "approve", "--index", "1", "--reply", "Yes", now=NOW)
        self.assertIn("PAPER", out)
        self.assertNotIn('"mode": "place"', out)
        self.run_cli("ticket", "fill", "--symbol", "DEMO", "--side", "BUY", "--qty", "68", "--price", "1053", now=NOW)
        self.run_cli("ticket", "flatten", "--symbol", "DEMO", now=NOW)
        self.run_cli("risk", now="2026-12-11 15:20")             # exits pass even late
        self.run_cli("ticket", "approve", "--index", "1", "--reply", "yes", now="2026-12-11 15:20")
        self.run_cli("ticket", "fill", "--symbol", "DEMO", "--side", "SELL", "--qty", "68", "--price", "1060",
                     now="2026-12-11 15:20")
        out, _ = self.run_cli("ticket", "pnl", now="2026-12-11 15:21")
        self.assertIn("gross Rs 476.00", out)
        self.assertNotIn("OPEN", out)

    def test_broker_live_prints_mcp_args_and_duplicate_block(self):
        self.ready(paper=False, live_gate_min_trades=0)
        self.run_cli("size", "--write", now=NOW)
        out, _ = self.run_cli("ticket", "approve", "--index", "1", "--reply", "yes", now=NOW, ok=False)
        self.assertIn("REFUSED", out)                           # no risk PASS yet
        self.run_cli("risk", now=NOW)
        out, _ = self.run_cli("ticket", "approve", "--index", "1", "--reply", "yes", now=NOW)
        args = json.loads(out[out.index("{"):out.index("}") + 1])
        self.assertEqual(args["mode"], "place")
        self.assertEqual((args["tradingsymbol"], args["quantity"], args["product"]), ("DEMO", 68, "MIS"))
        self.assertNotIn("role", args)
        self.run_cli("ticket", "result", "--index", "1", "--status", "placed", "--order-id", "123", now=NOW)
        out, code = self.run_cli("risk", now=NOW, ok=False)
        self.assertIn("NO  not a duplicate", out)

    def paper_record(self, nets, day="2026-12-10"):
        self.write({"positions": {}, "realized": [
            {"date": day, "symbol": "DEMO", "qty": 10, "entry": 100, "exit": 100, "gross": n, "charges": 0,
             "net": n, "risk": 500.0, "paper": True} for n in nets]}, "portfolio.json")

    def test_go_live_gate(self):
        self.ready(paper=False)
        self.run_cli("size", "--write", now=NOW)
        self.run_cli("risk", now=NOW)
        out, code = self.run_cli("ticket", "approve", "--index", "1", "--reply", "yes", now=NOW, ok=False)
        self.assertIn("REFUSED by the go-live gate: no closed paper trades", out)
        self.paper_record([300, -500] * 10)                     # 20 trades, losing on average
        out, code = self.run_cli("ticket", "approve", "--index", "1", "--reply", "yes", now=NOW, ok=False)
        self.assertIn("average -0.20R", out)
        self.paper_record([800, -500] * 10)                     # 20 trades, +0.30R
        out, _ = self.run_cli("ticket", "approve", "--index", "1", "--reply", "yes", now=NOW)
        self.assertIn('"mode": "place"', out)

    def test_stats(self):
        self.paper_record([800, -500, -500, 800])
        out, _ = self.run_cli("ticket", "stats", now=NOW)
        self.assertIn("closed paper trades: 4   win rate 50%", out)
        self.assertIn("worst losing streak 2", out)
        self.assertIn("go-live gate: CLOSED", out)

    def test_two_losses_stop_the_day(self):
        self.ready()
        self.run_cli("size", "--write", now=NOW)
        self.paper_record([-400, -450], day="2026-12-11")
        out, code = self.run_cli("risk", now=NOW, ok=False)
        self.assertIn("NO  losses in a row today 2 < 2", out)
        self.paper_record([-400, 300], day="2026-12-11")
        out, code = self.run_cli("risk", now=NOW)
        self.assertIn("ENTRY PASS", out)

    def test_daily_limits(self):
        self.ready(max_trades_per_day=1)
        self.run_cli("size", "--write", now=NOW)
        self.run_cli("risk", now=NOW)
        self.run_cli("ticket", "approve", "--index", "1", "--reply", "yes", now=NOW)
        book = self.read("orders.json")
        book["orders"][0]["price"] = 1053.1                    # a different order, same day
        self.write(book, "orders.json")
        out, code = self.run_cli("risk", now=NOW, ok=False)
        self.assertIn("NO  trades today 1 < 1", out)


class Alerts(Workspace):
    def test_ring_once(self):
        self.run_cli("alerts", "add", "RELIANCE", "--above", "1290")
        self.write({"quotes": {"RELIANCE": {"last": 1291, "prev_close": 1284.7}}}, "prices.json")
        out, _ = self.run_cli("alerts", "check", "--offline", now="2026-12-15 10:00")
        self.assertIn("RING #1", out)
        out, _ = self.run_cli("alerts", "check", "--offline", now="2026-12-15 10:01")
        self.assertIn("nothing hit (0 live", out)

    def test_time_and_pct(self):
        self.run_cli("alerts", "add", "--at", "15:10", "--note", "flatten", now="2026-12-15 09:00")
        self.run_cli("alerts", "add", "SBIN", "--pct", "1")
        self.write({"quotes": {"SBIN": {"last": 1127.1, "prev_close": 1141}}}, "prices.json")
        out, _ = self.run_cli("alerts", "check", "--offline", now="2026-12-15 15:09")
        self.assertIn("SBIN moves", out)
        self.assertNotIn("at 15:10", out)
        out, _ = self.run_cli("alerts", "check", "--offline", now="2026-12-15 15:10")
        self.assertIn("at 15:10", out)

    def test_status_holiday(self):
        out, _ = self.run_cli("alerts", "status", now="2026-12-25 10:00")
        self.assertIn("holiday: Christmas", out)
        self.assertIn("next session: Mon 28 Dec", out)


if __name__ == "__main__":
    unittest.main()
