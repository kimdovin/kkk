from dataclasses import dataclass


@dataclass(frozen=True)
class Fill:
    qty: float
    price: float
    fee: float = 0.0


class OrderRejected(RuntimeError):
    """주문이 접수되지 않은 것이 확실한 경우에만 사용한다."""


class PaperBroker:
    """실제 주문 없이 주어진 가격에 비용을 더해 체결을 흉내 낸다."""

    def __init__(self, prices, cfg):
        self.prices, self.cfg, self.fills = prices, cfg, {}

    def price(self, symbol):
        return self.prices[symbol]

    def submit(self, side, symbol, amount, client_id):
        """buy의 amount는 달러, sell의 amount는 주식 수. 주문 번호를 반환한다."""
        fee_rate, slip = self.cfg.fee_pct / 100, self.cfg.slippage_pct / 100
        if side == "buy":
            price, fee = self.price(symbol) * (1 + slip), amount * fee_rate
            self.fills[client_id] = Fill((amount - fee) / price, price, fee)
        else:
            price = self.price(symbol) * (1 - slip)
            self.fills[client_id] = Fill(amount, price, amount * price * fee_rate)
        return client_id

    def wait(self, order_id):
        """종료된 주문의 체결 결과. 아직 진행 중이면 None."""
        return self.fills.get(order_id)
