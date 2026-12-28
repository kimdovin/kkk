import os
import uuid

from .strategy import want_long


class PendingOrder(RuntimeError):
    pass


def step(cfg, state, broker, closes, day, stop_file, log=print):
    """한 번 점검한다. closes는 '마감된' 일봉 종가만, day는 미국 동부 날짜."""
    d = state.data
    if d["pending"]:
        raise PendingOrder(f"결과가 확인되지 않은 주문이 있습니다: {d['pending']}. "
                           "계좌에서 체결 여부를 확인하기 전에는 새 주문을 내지 않습니다")
    if os.path.exists(stop_file):
        log("STOP 파일이 있어 모든 주문을 중지합니다")
        return
    pos = d["positions"]
    prices = {s: broker.price(s) for s in {*cfg.symbols, *pos}}
    if any(not p > 0 for p in prices.values()):
        raise ValueError(f"잘못된 현재가: {prices}")

    def pnl():
        return d["realized"] + sum(p["qty"] * prices[s] - p["cost"] for s, p in pos.items())

    if d["day"] != day:
        d["day"], d["day_start"] = day, pnl()
        state.save()

    def order(side, symbol, amount):
        client_id = uuid.uuid4().hex
        # 전송 전에 저장: 응답을 못 받아도 재실행 때 중복 주문하지 않는다.
        d["pending"] = {"id": client_id, "side": side, "symbol": symbol, "amount": amount}
        state.save()
        fill = getattr(broker, side)(symbol, amount, client_id)
        if side == "buy" and fill.qty > 0:
            pos[symbol] = {"qty": fill.qty, "cost": fill.qty * fill.price + fill.fee}
        elif side == "sell" and fill.qty > 0:
            p = pos[symbol]
            part = min(1.0, fill.qty / p["qty"])
            d["realized"] += fill.qty * fill.price - fill.fee - p["cost"] * part
            if part > 1 - 1e-9:
                del pos[symbol]
            else:
                p["qty"] -= fill.qty
                p["cost"] *= 1 - part
        d["pending"] = None
        state.save()
        log(f"{side} {symbol} {fill.qty:.6f}주 @ ${fill.price:.2f}")

    signals = {s: want_long(closes.get(s, []), cfg.fast, cfg.slow) for s in prices}
    # 매도를 먼저 처리한다. 신호가 None(데이터 부족)이면 손절만 적용한다.
    for s in list(pos):
        value = pos[s]["qty"] * prices[s]
        stop = value <= pos[s]["cost"] * (1 - cfg.stop_loss_pct / 100)
        if stop or signals[s] is False:
            if stop and s not in d["stopped"]:
                d["stopped"].append(s)
            order("sell", s, pos[s]["qty"])
    d["stopped"] = [s for s in d["stopped"] if signals.get(s) is not False]
    state.save()

    for s in cfg.symbols:
        if s in pos or s in d["stopped"] or signals[s] is not True:
            continue
        if pnl() - d["day_start"] <= -cfg.max_daily_loss_usd:
            log("일일 손실 한도에 도달해 오늘은 더 사지 않습니다")
            break
        if sum(p["cost"] for p in pos.values()) + cfg.order_usd > cfg.max_total_usd + 1e-9:
            log(f"총 투자 한도 때문에 {s} 매수를 건너뜁니다")
            continue
        order("buy", s, cfg.order_usd)
    log(f"봇 누적 손익 ${pnl():.2f}, 보유 {sorted(pos) or '없음'}")
