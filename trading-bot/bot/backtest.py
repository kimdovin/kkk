"""종가로 신호를 내고 다음 날 시가에 체결한다(미래 데이터 사용 방지)."""
import csv
from dataclasses import dataclass
from datetime import date

from .strategy import want_long


@dataclass(frozen=True)
class Bar:
    day: str
    open: float
    high: float
    low: float
    close: float


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [{k.strip().lower(): v for k, v in r.items() if k} for r in csv.DictReader(f)]
    bars = [Bar(date.fromisoformat(r["date"][:10]).isoformat(),
                *(float(r[k]) for k in ("open", "high", "low", "close"))) for r in rows]
    bars.sort(key=lambda b: b.day)
    if len({b.day for b in bars}) != len(bars):
        raise ValueError("CSV에 중복된 날짜가 있습니다")
    if any(not 0 < b.low <= min(b.open, b.close) <= max(b.open, b.close) <= b.high for b in bars):
        raise ValueError("CSV에 잘못된 가격이 있습니다")
    return bars


def run(bars, cfg):
    """첫 slow일은 준비 기간. 자금 100%를 투입했을 때의 비율로 계산한다."""
    if len(bars) <= cfg.slow:
        raise ValueError(f"일봉이 {cfg.slow + 1}개 이상 필요합니다")
    cost = (cfg.fee_pct + cfg.slippage_pct) / 100
    cash, qty, entry = 1.0, 0.0, 0.0
    peak, drawdown, trades = 1.0, 0.0, []
    stopped = False

    def sell(price):
        nonlocal cash, qty
        cash = qty * price * (1 - cost)
        trades.append(price * (1 - cost) / (entry * (1 + cost)) - 1)
        qty = 0.0

    for i in range(cfg.slow, len(bars)):
        bar = bars[i]
        signal = want_long([b.close for b in bars[i - cfg.slow:i]], cfg.fast, cfg.slow)
        if not signal:
            stopped = False
        if qty and not signal:
            sell(bar.open)
        elif not qty and signal and not stopped:
            entry = bar.open
            qty, cash = cash / (entry * (1 + cost)), 0.0
        if qty:
            stop = entry * (1 - cfg.stop_loss_pct / 100)
            if bar.low <= stop:
                sell(min(bar.open, stop))  # 갭 하락이면 시가에 체결
                stopped = True  # 추세가 꺾였다 되살아날 때까지 재진입 금지
            elif bar.high >= entry * (1 + cfg.take_profit_pct / 100):
                # 같은 날 둘 다 닿으면 순서를 알 수 없으므로 불리한 손절로 계산한다
                sell(max(bar.open, entry * (1 + cfg.take_profit_pct / 100)))
                stopped = True
        equity = cash + qty * bar.close
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
    hold = bars[-1].close / (bars[cfg.slow].open * (1 + cost)) - 1
    return {"기간": f"{bars[cfg.slow].day} ~ {bars[-1].day}",
            "전략 수익률": equity - 1, "단순보유 수익률": hold,
            "최대 낙폭": drawdown, "완료 거래": len(trades),
            "승률": sum(t > 0 for t in trades) / len(trades) if trades else None}
