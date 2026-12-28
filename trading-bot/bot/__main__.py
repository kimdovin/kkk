import argparse
import os

from . import backtest
from .broker import PaperBroker
from .config import load
from .engine import step
from .state import State

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    p = argparse.ArgumentParser(prog="python -m bot")
    p.add_argument("--config", default=os.path.join(ROOT, "config.json"))
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, text in (("backtest", "과거 데이터 검증"), ("replay", "모의매매 엔진을 과거 데이터로 재생")):
        c = sub.add_parser(name, help=text)
        c.add_argument("csv", help="Date,Open,High,Low,Close 열이 있는 수정주가 일봉 CSV")
        if name == "replay":
            c.add_argument("--symbol", required=True)
    a = p.parse_args()
    cfg = load(a.config)
    bars = backtest.read_csv(a.csv)
    if a.cmd == "backtest":
        for k, v in backtest.run(bars, cfg).items():
            print(f"{k}: {v:.2%}" if isinstance(v, float) else f"{k}: {'-' if v is None else v}")
        return
    if a.symbol not in cfg.symbols:
        p.error("--symbol 은 config.json의 symbols에 있어야 합니다")
    path = os.path.join(ROOT, "state", "replay.json")
    if os.path.exists(path):
        os.remove(path)
    state = State(path)
    for i in range(cfg.slow, len(bars)):
        broker = PaperBroker({s: bars[i].open for s in [a.symbol]}, cfg)
        one = type(cfg)(**{**cfg.__dict__, "symbols": (a.symbol,)})
        step(one, state, broker, {a.symbol: [b.close for b in bars[i - cfg.slow:i]]},
             bars[i].day, os.path.join(ROOT, "STOP"),
             log=lambda m, day=bars[i].day: None if m.startswith("봇 누적") else print(day, m))
    print(f"실현 손익 ${state.data['realized']:.2f}, 남은 보유 {state.data['positions']}")


if __name__ == "__main__":
    main()
