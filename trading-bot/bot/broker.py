from dataclasses import dataclass


@dataclass(frozen=True)
class Fill:
    qty: float
    price: float
    fee: float = 0.0


class PaperBroker:
    """실제 주문 없이 주어진 가격에 비용을 더해 체결을 흉내 낸다."""

    def __init__(self, prices, cfg):
        self.prices, self.cfg = prices, cfg

    def price(self, symbol):
        return self.prices[symbol]

    def buy(self, symbol, usd, client_id):
        price = self.price(symbol) * (1 + self.cfg.slippage_pct / 100)
        fee = usd * self.cfg.fee_pct / 100
        return Fill((usd - fee) / price, price, fee)

    def sell(self, symbol, qty, client_id):
        price = self.price(symbol) * (1 - self.cfg.slippage_pct / 100)
        return Fill(qty, price, qty * price * self.cfg.fee_pct / 100)
