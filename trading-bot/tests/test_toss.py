import json
import os
import tempfile
import unittest
from datetime import datetime

from bot.broker import OrderRejected
from bot.config import Config
from bot.engine import PendingOrder, step
from bot.state import State
from bot.toss import ApiError, Toss


class Fake:
    """공식 명세의 응답 형식을 흉내 내는 서버."""

    def __init__(self, **routes):
        self.routes, self.calls = routes, []

    def __call__(self, method, url, headers, body):
        path = url.split("tossinvest.com")[1].split("?")[0]
        self.calls.append((method, path, headers, body))
        if path == "/oauth2/token":
            return 200, {}, b'{"access_token":"t","token_type":"Bearer","expires_in":86400}'
        for key, answers in self.routes.items():
            if path.endswith(key.replace("_", "-")):
                a = answers.pop(0) if len(answers) > 1 else answers[0]
                if isinstance(a, Exception):
                    raise a
                status, payload = a
                return status, {"Retry-After": "1"}, json.dumps(
                    {"result": payload} if status == 200 else {"error": payload}).encode()
        raise AssertionError(path)

    def bodies(self):
        return [json.loads(b) for m, p, h, b in self.calls if p == "/api/v1/orders"]


def toss(**routes):
    fake = Fake(**routes)
    return Toss("id", "secret", "1", http=fake, sleep=lambda s: None), fake


def filled(status="FILLED", qty="0.04"):
    return 200, {"status": status, "execution": {"filledQuantity": qty, "averageFilledPrice": "500",
                                                "commission": "0.02", "tax": None}}


CAL = 200, {"today": {"date": "2026-03-25", "regularMarket": {
    "startTime": "2026-03-25T22:30:00+09:00", "endTime": "2026-03-26T05:00:00+09:00"}},
    "previousBusinessDay": {"date": "2026-03-24"}}


class TossTest(unittest.TestCase):
    def test_order_bodies(self):
        t, f = toss(orders=[(200, {"orderId": "x"})], sellable_quantity=[(200, {"sellableQuantity": "1"})])
        t.submit("buy", "SPY", 20, "c1")
        t.submit("sell", "SPY", 0.0412349, "c2")
        buy, sell = f.bodies()
        self.assertEqual(buy, {"clientOrderId": "c1", "symbol": "SPY", "side": "BUY",
                               "orderType": "MARKET", "orderAmount": "20.00"})
        self.assertEqual((sell["quantity"], "orderAmount" in sell), ("0.041234", False))
        self.assertEqual(f.calls[-1][2]["X-Tossinvest-Account"], "1")

    def test_never_sells_more_than_sellable(self):
        t, f = toss(sellable_quantity=[(200, {"sellableQuantity": "0.01"})])
        with self.assertRaises(OrderRejected):
            t.submit("sell", "SPY", 0.04, "c")
        self.assertEqual(f.bodies(), [])

    def test_rejected_versus_unknown(self):
        for status, error in ((422, OrderRejected), (429, OrderRejected), (500, ApiError)):
            t, f = toss(orders=[(status, {"code": "e", "message": "m"})])
            with self.assertRaises(error):
                t.submit("buy", "SPY", 20, "c")
            self.assertEqual(len(f.bodies()), 1)

    def test_token_reissue_and_get_retry(self):
        t, _ = toss(prices=[(401, {}), (429, {}), (200, [{"symbol": "SPY", "lastPrice": "5", "currency": "USD"}])])
        self.assertEqual(t.price("SPY"), 5)

    def test_session_window(self):
        t, _ = toss(US=[CAL])
        at = lambda s: t.session(datetime.fromisoformat(s))
        self.assertIsNone(at("2026-03-25T22:29:59+09:00"))
        self.assertEqual(at("2026-03-25T22:30:00+09:00"), ("2026-03-25", "2026-03-24"))
        self.assertIsNone(at("2026-03-26T04:00:00+09:00"))

    def test_closes_excludes_today_and_rejects_stale(self):
        rows = [{"timestamp": f"2026-03-{d}T00:00:00-04:00", "closePrice": str(d)} for d in (25, 24, 23)]
        t, _ = toss(candles=[(200, {"candles": rows})])
        self.assertEqual(t.closes("SPY", "2026-03-25", "2026-03-24", 2), [23, 24])
        self.assertEqual(t.closes("SPY", "2026-03-26", "2026-03-25", 2), [23, 24, 25])
        self.assertEqual(t.closes("SPY", "2026-03-27", "2026-03-26", 2), [])


class RecoveryTest(unittest.TestCase):
    CFG = Config(("SPY",), 2, 3, 20, 50, 5, 7, 15, 0, 0)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "s.json")

    def go(self, t):
        state = State(self.path)
        step(self.CFG, state, t, {"SPY": [1, 2, 3]}, "d", self.path + "STOP", log=lambda m: None)

    PRICE = [(200, [{"symbol": "SPY", "lastPrice": "500", "currency": "USD"}])]

    def test_slow_fill_is_picked_up_next_time(self):
        t, f = toss(prices=self.PRICE, orders=[(200, {"orderId": "x"})], x=[filled("PENDING", "0")])
        with self.assertRaises(PendingOrder):
            self.go(t)
        f.routes["x"] = [filled()]
        self.go(t)
        self.assertEqual(len(f.bodies()), 1)
        self.assertAlmostEqual(State(self.path).data["positions"]["SPY"]["cost"], 20.02)

    def test_timeout_blocks_new_orders(self):
        t, f = toss(prices=self.PRICE, orders=[TimeoutError()])
        with self.assertRaises(TimeoutError):
            self.go(t)
        with self.assertRaises(PendingOrder):
            self.go(t)
        self.assertEqual(len(f.bodies()), 1)

    def test_rejected_buy_is_not_repeated_same_day(self):
        t, f = toss(prices=self.PRICE, orders=[(422, {"code": "insufficient-buying-power"})])
        self.go(t)
        self.go(t)
        self.assertEqual(len(f.bodies()), 1)


if __name__ == "__main__":
    unittest.main()
