import argparse
import itertools
import os
import socket
import sys
import time
from dataclasses import replace

from . import backtest
from .broker import Fill, PaperBroker
from .config import load
from .engine import PendingOrder, apply_fill, step
from .state import State
from .strategy import want_long
from .toss import ApiError, Toss
from .web import Screen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOP = os.path.join(ROOT, "STOP")


def path(name):
    return os.path.join(ROOT, "state", name + ".json")


def log(message):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), message, flush=True)


def connect():
    env = {}
    if os.path.exists(os.path.join(ROOT, ".env")):
        with open(os.path.join(ROOT, ".env"), encoding="utf-8-sig") as f:
            for line in f:
                key, sep, value = line.strip().partition("=")
                if sep and not key.startswith("#"):
                    env[key.strip()] = value.strip()
    env.update({k: v for k, v in os.environ.items() if k.startswith("TOSS_")})
    if not env.get("TOSS_CLIENT_ID") or not env.get("TOSS_CLIENT_SECRET"):
        sys.exit(".env에 TOSS_CLIENT_ID와 TOSS_CLIENT_SECRET을 넣으세요")
    toss = Toss(env["TOSS_CLIENT_ID"], env["TOSS_CLIENT_SECRET"], env.get("TOSS_ACCOUNT_SEQ"))
    toss.select_account()
    return toss


def lock():
    """봇을 두 개 켜서 중복 주문하는 일을 막는다. 프로세스가 끝나면 자동 해제된다."""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", 47613))
    except OSError:
        sys.exit("봇이 이미 실행 중입니다")
    return s


def tick(cfg, toss, state, live, log):
    session = toss.session()
    if not session:
        log("주문 가능 시간이 아닙니다 (미국 정규장 시작 ~ 종료 1시간 전)")
        return
    today, previous = session
    symbols = {*cfg.symbols, *state.data["positions"]}
    closes = {s: toss.closes(s, today, previous, cfg.slow) for s in symbols}
    for s, c in closes.items():
        if len(c) < cfg.slow:
            log(f"{s}: 일봉이 부족하거나 최신이 아니어서 신호를 보류합니다")
    broker = toss if live else PaperBroker({s: toss.price(s) for s in symbols}, cfg)
    step(cfg, state, broker, closes, today, STOP, log=log)


def refresh(screen, cfg, toss, state):
    """화면용 시세. 실패해도 매매에는 영향을 주지 않는다."""
    try:
        market = {}
        for s in {*cfg.symbols, *state.data["positions"]}:
            rows = toss.history(s, 200)
            market[s] = {"price": toss.price(s), "rows": rows,
                         "signal": want_long([c for _, c in rows], cfg.fast, cfg.slow)}
        screen.update(market, state.data)
    except (ApiError, OSError, ValueError, KeyError) as e:
        screen.log(f"화면 시세 갱신 실패: {e}")


def demo(cfg):
    """키 없이 화면을 미리 본다. 가격은 전부 임의로 만든 값이다."""
    import random
    import tempfile
    from datetime import date, timedelta
    with tempfile.TemporaryDirectory() as tmp:
        stop, state = os.path.join(tmp, "STOP"), State(os.path.join(tmp, "demo.json"))
        rng, day = random.Random(4), date(2025, 1, 1)
        rows = {s: [] for s in cfg.symbols}
        prices = {s: rng.uniform(150, 500) for s in cfg.symbols}
        screen, warmup = Screen(cfg, "demo", stop), cfg.slow + 160
        for i in itertools.count():
            day += timedelta(days=3 if day.weekday() == 4 else 1)
            for n, s in enumerate(cfg.symbols):
                drift = 0.004 if (i + n * 23) // 45 % 2 else -0.003
                prices[s] *= 1 + rng.gauss(drift, 0.012)
            if i >= cfg.slow + 60:
                step(cfg, state, PaperBroker(dict(prices), cfg),
                     {s: [c for _, c in r] for s, r in rows.items()}, day.isoformat(), stop,
                     log=screen.log if i > warmup else lambda m: None, stamp=day.isoformat())
            for s in cfg.symbols:
                rows[s].append((day.isoformat(), prices[s]))
            if i < warmup:
                continue
            screen.update({s: {"price": prices[s], "rows": r[-200:],
                               "signal": want_long([c for _, c in r], cfg.fast, cfg.slow)}
                           for s, r in rows.items()}, state.data)
            if i == warmup:
                log(f"예시 화면: {screen.url}  (끄기: Ctrl+C)")
                screen.open()
            time.sleep(1)


def run(cfg, live, loop, show):
    guard = lock()  # noqa: F841 - 종료할 때까지 잡고 있어야 한다
    toss = connect()
    state = State(path("live" if live else "paper"))
    log(f"{'*** 실거래 ***' if live else '모의매매'} {', '.join(cfg.symbols)} | 1회 ${cfg.order_usd}"
        f" | 총 ${cfg.max_total_usd} | 일일 손실 한도 ${cfg.max_daily_loss_usd}")
    screen = None
    if loop and show:
        screen = Screen(cfg, "live" if live else "paper", STOP)
        log(f"화면: {screen.url}")
        screen.open()
    while True:
        say = screen.log if screen else log
        try:
            tick(cfg, toss, state, live, say)
        except PendingOrder as e:
            if not loop or not (state.data["pending"] or {}).get("order_id"):
                sys.exit(f"{e}\n토스 앱에서 확인한 뒤 resolve 명령으로 정리하세요")
            say(str(e))
        except (ApiError, OSError) as e:
            say(f"통신 오류: {e}")
            if not loop:
                sys.exit(1)
        if not loop:
            return
        if screen:
            refresh(screen, cfg, toss, state)
        time.sleep(60)


def resolve(args):
    guard = lock()  # noqa: F841
    state = State(path("live"))
    pending = state.data["pending"]
    if not pending:
        sys.exit("정리할 주문이 없습니다")
    print("정리할 주문:", pending)
    if args.not_placed:
        if pending.get("order_id"):
            sys.exit("토스가 접수한 주문입니다. --not-placed를 쓸 수 없습니다. run을 다시 실행하세요")
        fill = Fill(0.0, 0.0)
    else:
        qty, price, fee = args.filled
        if qty <= 0 or price <= 0 or fee < 0:
            sys.exit("수량과 가격은 양수, 수수료는 0 이상이어야 합니다")
        fill = Fill(qty, price, fee)
    apply_fill(state, fill)
    print("정리했습니다:", state.data["positions"])


def replay(cfg, bars, symbol):
    if os.path.exists(path("replay")):
        os.remove(path("replay"))
    state, one = State(path("replay")), replace(cfg, symbols=(symbol,))
    for i in range(cfg.slow, len(bars)):
        day = bars[i].day
        step(one, state, PaperBroker({symbol: bars[i].open}, cfg),
             {symbol: [b.close for b in bars[i - cfg.slow:i]]}, day, STOP,
             log=lambda m: None if m.startswith("봇 누적") else print(day, m))
    print(f"실현 손익 ${state.data['realized']:.2f}, 남은 보유 {state.data['positions']}")


def main():
    p = argparse.ArgumentParser(prog="python -m bot")
    p.add_argument("--config", default=os.path.join(ROOT, "config.json"))
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("backtest", help="과거 데이터 검증")
    c.add_argument("csv", help="Date,Open,High,Low,Close 열이 있는 수정주가 일봉 CSV")
    c = sub.add_parser("replay", help="봇 엔진을 과거 데이터로 재생")
    c.add_argument("csv")
    c.add_argument("--symbol", required=True)
    sub.add_parser("check", help="토스 연결 확인 (주문 없음)")
    c = sub.add_parser("run", help="실시간 시세로 매매. 기본은 모의매매")
    c.add_argument("--live", action="store_true", help="실제 돈으로 주문")
    c.add_argument("--loop", action="store_true", help="1분마다 계속 점검")
    c.add_argument("--no-screen", action="store_true", help="브라우저 화면을 띄우지 않음")
    sub.add_parser("demo", help="키 없이 예시 데이터로 화면 미리 보기")
    c = sub.add_parser("resolve", help="결과를 모르는 실거래 주문을 직접 정리")
    g = c.add_mutually_exclusive_group(required=True)
    g.add_argument("--not-placed", action="store_true", help="토스 앱에서 주문이 없음을 확인함")
    g.add_argument("--filled", nargs=3, type=float, metavar=("수량", "평균가", "수수료"))
    a = p.parse_args()
    cfg = load(a.config)
    if a.cmd == "backtest":
        for k, v in backtest.run(backtest.read_csv(a.csv), cfg).items():
            print(f"{k}: {v:.2%}" if isinstance(v, float) else f"{k}: {'-' if v is None else v}")
    elif a.cmd == "replay":
        replay(cfg, backtest.read_csv(a.csv), a.symbol)
    elif a.cmd == "check":
        toss = connect()
        print("연결 성공. 달러 매수 가능 금액: $%.2f" % toss.buying_power())
        print("미국 주식 수수료(%):", toss.commission_pct(), "/ 설정값:", cfg.fee_pct)
        for s in cfg.symbols:
            print(s, toss.price(s))
        print("지금 주문 가능:", "예" if toss.session() else "아니오")
    elif a.cmd == "run":
        run(cfg, a.live, a.loop, not a.no_screen)
    elif a.cmd == "demo":
        demo(cfg)
    else:
        resolve(a)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ApiError, OSError, ValueError) as e:
        sys.exit(f"오류: {e}")
