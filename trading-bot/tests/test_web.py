import json
import os
import tempfile
import unittest
import urllib.error
import urllib.request

from bot.config import Config
from bot.state import State
from bot.web import Screen


class ScreenTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stop = os.path.join(tmp.name, "STOP")
        self.screen = Screen(Config(("SPY",), 2, 3, 20, 50, 5, 10, 20, 0, 0), "paper", self.stop, port=0)
        self.addCleanup(self.screen.server.server_close)
        self.addCleanup(self.screen.server.shutdown)
        self.state = State(os.path.join(tmp.name, "s.json")).data

    def ask(self, path, method="GET", **headers):
        req = urllib.request.Request(self.screen.url + path, method=method,
                                     headers={k.replace("_", "-"): v for k, v in headers.items()})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            e.close()
            return e.code, b""

    def test_only_local_page_can_read_or_stop(self):
        self.assertEqual(self.ask("/api/status", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("/api/stop", "POST")[0], 403)
        self.assertFalse(os.path.exists(self.stop))
        self.assertEqual(self.ask("/api/stop", "POST", X_Bot="1")[0], 200)
        self.assertTrue(os.path.exists(self.stop))
        self.ask("/api/resume", "POST", X_Bot="1")
        self.assertFalse(os.path.exists(self.stop))

    def test_profit(self):
        self.state["positions"]["SPY"] = {"qty": 2, "cost": 20}
        self.state["realized"] = 1
        rows = [(f"2026-01-0{i}", float(i)) for i in range(1, 5)]
        self.screen.update({"SPY": {"price": 12.0, "rows": rows, "signal": True}}, self.state)
        d = json.loads(self.ask("/api/status")[1])
        self.assertEqual((d["total"], d["unrealized"], d["symbols"][0]["held"]["stop"],
                          d["symbols"][0]["held"]["take"], d["symbols"][0]["status"]), (5, 4, 9, 12, "보유 중"))
        self.assertEqual(d["symbols"][0]["fast"], [None, 1.5, 2.5, 3.5])


if __name__ == "__main__":
    unittest.main()
