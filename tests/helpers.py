import datetime as dt
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TESTS)
FIX = os.path.join(TESTS, "fixtures")
sys.path.insert(0, TESTS)
import synth  # noqa: E402

SCRIPTS = {
    "data": "nse-data/kitedata.py", "scan": "nse-scanner/scan.py", "entry": "nse-entry/entry.py",
    "exit": "nse-exit/exit.py", "tm": "nse-timemachine/timemachine.py", "size": "nse-budget/size.py",
    "risk": "nse-risk/check.py", "ticket": "nse-broker/ticket.py", "alerts": "nse-alerts/alerts.py",
    "news": "nse-news/news.py", "bnf": "nse-banknifty/bnf.py",
}


def load_module(key):
    path = os.path.join(ROOT, SCRIPTS[key])
    spec = importlib.util.spec_from_file_location("m_" + key, path)
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, os.path.dirname(path))
    spec.loader.exec_module(mod)
    return mod


class Workspace(unittest.TestCase):
    """Each test gets its own trader/ folder."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nsedt-")
        self.tdir = os.path.join(self.tmp, "trader")
        os.makedirs(self.tdir)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_cli(self, key, *args, now=None, ok=True, codes=(0,)):
        env = dict(os.environ, TRADER_DIR=self.tdir, PYTHONIOENCODING="utf-8")
        env.pop("KITE_API_KEY", None)
        env.pop("KITE_ACCESS_TOKEN", None)
        if now:
            env["NSE_NOW"] = now
        else:
            env.pop("NSE_NOW", None)
        p = subprocess.run([sys.executable, "-I", os.path.join(ROOT, SCRIPTS[key])] + list(args),
                           cwd=self.tmp, env=env, capture_output=True, text=True, timeout=120)
        out = p.stdout + p.stderr
        if ok and p.returncode not in codes:
            self.fail("%s %s exited %d:\n%s" % (key, " ".join(args), p.returncode, out))
        return out, p.returncode

    def config(self, **kw):
        with open(os.path.join(self.tdir, "config.json"), "w") as f:
            json.dump(kw, f)

    def read(self, *parts):
        with open(os.path.join(self.tdir, *parts), encoding="utf-8") as f:
            return json.load(f)

    def write(self, obj, *parts):
        path = os.path.join(self.tdir, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f)

    def demo(self, symbol="DEMO", day=dt.date(2026, 12, 11), seed=4):
        synth.write(self.tdir, synth.make_5m(symbol, day, seed=seed))
        synth.write(self.tdir, synth.make_day(symbol, day - dt.timedelta(days=1)))
