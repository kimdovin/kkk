import os
import time
import uuid

from .broker import OrderRejected
from .strategy import strength


KOREAN = {"buy": "매수", "sell": "매도"}


class PendingOrder(RuntimeError):
    pass


def apply_fill(state, fill):
    """진행 중이던 주문의 체결 결과를 장부에 반영한다."""
    d = state.data
    side, symbol = d["pending"]["side"], d["pending"]["symbol"]
    pos, before = d["positions"], d["realized"]
    if side == "buy" and fill.qty > 0:
        pos[symbol] = {"qty": fill.qty, "cost": fill.qty * fill.price + fill.fee}
    elif side == "buy":
        d["no_buy"].append(symbol)
    elif fill.qty > 0:
        p = pos[symbol]
        part = min(1.0, fill.qty / p["qty"])
        d["realized"] += fill.qty * fill.price - fill.fee - p["cost"] * part
        if p["qty"] - fill.qty < 1e-6:  # 주문 최소 단위(소수점 6자리) 미만은 청산으로 본다
            del pos[symbol]
        else:
            p["qty"] -= fill.qty
            p["cost"] *= 1 - part
    if fill.qty > 0:
        d["trades"].append({"time": d["pending"].get("time"), "side": side, "symbol": symbol,
                            "qty": fill.qty, "price": fill.price, "fee": fill.fee,
                            "reason": d["pending"].get("reason", ""),
                            "profit": d["realized"] - before if side == "sell" else None})
    d["pending"] = None
    state.save()


def settle(state, broker, log):
    """이전 주문의 결과를 확인한다. 확인할 수 없으면 PendingOrder를 낸다."""
    p = state.data["pending"]
    if not p:
        return
    fill = broker.wait(p["order_id"]) if p.get("order_id") else None
    if fill is None:
        raise PendingOrder(f"결과가 확인되지 않은 주문: {p}. 확인 전에는 새 주문을 내지 않습니다")
    apply_fill(state, fill)
    log(f"{KOREAN[p['side']]} {p['symbol']} {fill.qty:.6f}주 @ ${fill.price:.2f}")


def step(cfg, state, broker, closes, day, stop_file, log=print, stamp=None):
    """한 번 점검한다. closes는 '마감된' 일봉 종가만, day는 미국 현지 거래일."""
    settle(state, broker, log)
    d = state.data
    if os.path.exists(stop_file):
        log("멈춤 상태라 주문하지 않습니다")
        return
    pos = d["positions"]
    prices = {s: broker.price(s) for s in {*cfg.symbols, *pos}}
    if any(not p > 0 for p in prices.values()):
        raise ValueError(f"잘못된 현재가: {prices}")

    def pnl():
        return d["realized"] + sum(p["qty"] * prices[s] - p["cost"] for s, p in pos.items())

    if d["day"] != day:
        # 직전 점검 때의 손익을 기준으로 삼아 밤사이 갭 하락도 오늘 손실에 넣는다
        d["day"], d["day_start"], d["no_buy"] = day, d["last_pnl"], []
        state.save()

    def order(side, symbol, amount, reason):
        if os.path.exists(stop_file):  # 점검 도중 멈춤을 눌러도 다음 주문부터 막는다
            return
        client_id = uuid.uuid4().hex
        # 전송 전에 저장: 응답을 못 받아도 재실행 때 중복 주문하지 않는다.
        d["pending"] = {"id": client_id, "side": side, "symbol": symbol, "amount": amount,
                        "reason": reason, "time": stamp or time.strftime("%Y-%m-%d %H:%M:%S")}
        state.save()
        try:
            d["pending"]["order_id"] = broker.submit(side, symbol, amount, client_id)
        except OrderRejected as e:
            d["pending"] = None
            if side == "buy":
                d["no_buy"].append(symbol)  # 거부된 매수는 오늘 다시 시도하지 않는다
            state.save()
            log(f"{KOREAN[side]} {symbol} 거부됨: {e}")
            return
        state.save()
        settle(state, broker, log)

    power = {s: strength(closes.get(s, []), cfg.fast, cfg.slow) for s in prices}
    signals = {s: None if v is None else v > 0 for s, v in power.items()}
    # 매도를 먼저 처리한다. 신호가 None(데이터 부족)이면 하한선과 상한선만 적용한다.
    for s in list(pos):
        value = pos[s]["qty"] * prices[s]
        stop = value <= pos[s]["cost"] * (1 - cfg.stop_loss_pct / 100)
        take = value >= pos[s]["cost"] * (1 + cfg.take_profit_pct / 100)
        if stop or take or signals[s] is False:
            # 추세가 꺾였다 되살아날 때까지 다시 사지 않는다
            if (stop or take) and s not in d["stopped"]:
                d["stopped"].append(s)
            order("sell", s, pos[s]["qty"], "하한선 손절" if stop else "상한선 익절" if take else "매도 신호")
    d["stopped"] = [s for s in d["stopped"] if signals.get(s) is not False]
    state.save()

    # 추세가 강한 종목부터 산다
    for s in sorted(cfg.symbols, key=lambda s: -(power[s] or 0)):
        if s in pos or s in d["stopped"] or s in d["no_buy"] or signals[s] is not True:
            continue
        if pnl() - d["day_start"] <= -cfg.max_daily_loss_usd:
            log("일일 손실 한도에 도달해 오늘은 더 사지 않습니다")
            break
        if sum(p["cost"] for p in pos.values()) + cfg.order_usd > cfg.max_total_usd + 1e-9:
            log(f"총 투자 한도 때문에 {s} 매수를 건너뜁니다")
            continue
        order("buy", s, cfg.order_usd, "매수 신호")
    d["last_pnl"] = pnl()
    state.save()
    log(f"봇 누적 손익 ${pnl():.2f}, 보유 {', '.join(sorted(pos)) or '없음'}")
