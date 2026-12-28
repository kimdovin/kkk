import json
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class Config:
    symbols: tuple
    fast: int
    slow: int
    order_usd: float
    max_total_usd: float
    max_daily_loss_usd: float
    stop_loss_pct: float
    take_profit_pct: float
    fee_pct: float
    slippage_pct: float

    def __post_init__(self):
        if not self.symbols or len(set(self.symbols)) != len(self.symbols):
            raise ValueError("symbols: 중복 없이 1개 이상 필요합니다")
        if not 0 < self.fast < self.slow:
            raise ValueError("0 < fast < slow 여야 합니다")
        if self.slow > 199:
            raise ValueError("slow는 199 이하여야 합니다 (토스 일봉 조회 한도)")
        if not 0 < self.order_usd <= self.max_total_usd:
            raise ValueError("0 < order_usd <= max_total_usd 여야 합니다")
        if self.max_daily_loss_usd <= 0 or not 0 < self.stop_loss_pct < 100 or self.take_profit_pct <= 0:
            raise ValueError("손실 한도나 상한선 값이 잘못되었습니다")
        if self.fee_pct < 0 or self.slippage_pct < 0:
            raise ValueError("비용은 0 이상이어야 합니다")


def load(path):
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    names = {f.name for f in fields(Config)}
    if set(raw) != names:
        raise ValueError(f"설정 항목 불일치: {sorted(set(raw) ^ names)}")
    raw["symbols"] = tuple(raw["symbols"])
    return Config(**raw)
