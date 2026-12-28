import os
import tempfile
import unittest
from dataclasses import replace

from bot.backtest import Bar, run
from bot.broker import PaperBroker
from bot.config import Config
from bot.engine import PendingOrder, step
from bot.state import State

CFG = Config(("A", "B"), 2, 3, 20, 30, 5, 10, 50, 0, 0)
UP, DOWN = [1, 2, 3], [3, 2, 1]


class EngineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "s.json")
        self.stop = os.path.join(self.tmp.name, "STOP")
        self.state = State(self.path)

    def go(self, a, b, sa, sb, day="d1", broker=None, cfg=CFG):
        step(cfg, self.state, broker or PaperBroker({"A": a, "B": b}, cfg),
             {"A": sa, "B": sb}, day, self.stop, log=lambda m: None)

    def held(self):
        return sorted(self.state.data["positions"])

    def test_total_limit_and_no_double_buy(self):
        self.go(10, 10, UP, UP)
        self.go(10, 10, UP, UP)
        self.assertEqual(self.held(), ["A"])
        self.assertAlmostEqual(self.state.data["positions"]["A"]["qty"], 2)

    def test_signal_exit_records_profit(self):
        self.go(10, 10, UP, DOWN)
        self.go(12, 10, DOWN, DOWN)
        self.assertEqual(self.held(), [])
        self.assertAlmostEqual(self.state.data["realized"], 4)

    def test_stop_loss_blocks_reentry_until_signal_resets(self):
        self.go(10, 10, UP, DOWN)
        self.go(8.9, 10, UP, DOWN)
        self.assertEqual(self.held(), [])
        self.go(9, 10, UP, DOWN, "d2")
        self.assertEqual(self.held(), [])
        self.go(9, 10, DOWN, DOWN, "d3")
        self.go(9, 10, UP, DOWN, "d4")
        self.assertEqual(self.held(), ["A"])

    def test_daily_loss_blocks_buys_only_that_day(self):
        self.go(10, 10, UP, DOWN)
        self.go(7, 10, UP, UP)
        self.assertEqual(self.held(), [])
        self.go(7, 10, UP, UP, "d2")
        self.assertEqual(self.held(), ["B"])

    def test_take_profit_then_waits(self):
        self.go(10, 10, UP, DOWN)
        self.go(15, 10, UP, DOWN)
        self.assertEqual(self.held(), [])
        self.assertEqual(self.state.data["trades"][-1]["reason"], "상한선 익절")
        self.go(15, 10, UP, DOWN, "d2")
        self.assertEqual(self.held(), [])

    def test_strongest_trend_first(self):
        self.go(10, 10, UP, [1, 2, 9])
        self.assertEqual(self.held(), ["B"])

    def test_stop_file(self):
        open(self.stop, "w").close()
        self.go(10, 10, UP, UP)
        self.assertEqual(self.held(), [])

    def test_lost_response_never_resubmits(self):
        class Lost(PaperBroker):
            def submit(self, *a):
                raise TimeoutError
        with self.assertRaises(TimeoutError):
            self.go(10, 10, UP, DOWN, broker=Lost({"A": 10, "B": 10}, CFG))
        self.state = State(self.path)
        with self.assertRaises(PendingOrder):
            self.go(10, 10, UP, DOWN)

    def test_missing_data_does_not_trade(self):
        self.go(10, 10, UP, DOWN)
        self.go(10, 10, [], [])
        self.assertEqual(self.held(), ["A"])


class BacktestTest(unittest.TestCase):
    def test_fills_next_open_and_charges_cost(self):
        bars = [Bar(str(i), o, max(o, c), min(o, c), c)
                for i, (o, c) in enumerate([(1, 1), (2, 2), (3, 3), (10, 11)])]
        self.assertAlmostEqual(run(bars, CFG)["전략 수익률"], 0.1)
        self.assertLess(run(bars, replace(CFG, fee_pct=1))["전략 수익률"], 0.1)

    def test_take_profit_fills_at_line(self):
        bars = [Bar("0", 1, 1, 1, 1), Bar("1", 2, 2, 2, 2), Bar("2", 3, 3, 3, 3),
                Bar("3", 10, 20, 10, 18)]
        self.assertAlmostEqual(run(bars, CFG)["전략 수익률"], 0.5)

    def test_gap_stop_fills_at_open(self):
        bars = [Bar("0", 1, 1, 1, 1), Bar("1", 2, 2, 2, 2), Bar("2", 3, 3, 3, 3),
                Bar("3", 10, 10, 10, 10), Bar("4", 5, 5, 5, 5)]
        self.assertAlmostEqual(run(bars, CFG)["전략 수익률"], -0.5)


if __name__ == "__main__":
    unittest.main()
