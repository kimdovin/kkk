"""본인 컴퓨터에서만 열리는 화면. 볼 수 있고, 멈춤과 다시 시작만 할 수 있다."""
import json
import os
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HTML = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screen.html")


NAMES = {"NVDA": "엔비디아", "AAPL": "애플", "MSFT": "마이크로소프트", "GOOGL": "구글", "AMZN": "아마존",
         "TSLA": "테슬라", "META": "메타", "NFLX": "넷플릭스", "AMD": "AMD", "SPY": "S&P 500 ETF",
         "QQQ": "나스닥 100 ETF"}


def averages(values, n):
    return [sum(values[i - n + 1:i + 1]) / n if i >= n - 1 else None for i in range(len(values))]


class Screen:
    def __init__(self, cfg, mode, stop_file, port=8765):
        self.cfg, self.stop_file = cfg, stop_file
        self.messages = deque(maxlen=50)
        self.data = {"mode": mode, "updated": None, "symbols": [], "trades": [],
                     "limits": {"order": cfg.order_usd, "total": cfg.max_total_usd,
                                "daily": cfg.max_daily_loss_usd, "stop": cfg.stop_loss_pct, "take": cfg.take_profit_pct,
                                "fast": cfg.fast, "slow": cfg.slow}}
        screen = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self, status, body=b"", kind="application/json"):
                self.send_response(status)
                self.send_header("Content-Type", kind + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(body)

            def local(self):  # 다른 웹사이트가 이 주소를 가장해 읽는 것을 막는다
                return self.headers.get("Host") in screen.hosts

            def do_GET(self):
                if not self.local():
                    return self.reply(403)
                if self.path == "/":
                    with open(HTML, "rb") as f:
                        return self.reply(200, f.read(), "text/html")
                if self.path == "/api/status":
                    return self.reply(200, json.dumps(screen.snapshot()).encode())
                self.reply(404)

            def do_POST(self):
                # 사용자 정의 헤더는 다른 사이트가 허락 없이 붙일 수 없다
                if not self.local() or self.headers.get("X-Bot") != "1":
                    return self.reply(403)
                if self.path == "/api/stop":
                    open(screen.stop_file, "w").close()
                    screen.log("화면에서 멈춤을 눌렀습니다")
                elif self.path == "/api/resume":
                    if os.path.exists(screen.stop_file):
                        os.remove(screen.stop_file)
                    screen.log("화면에서 다시 시작을 눌렀습니다")
                else:
                    return self.reply(404)
                self.reply(200, b"{}")

            def log_message(self, *args):
                pass

        try:
            self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        except OSError:
            self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        port = self.server.server_address[1]
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.url = f"http://127.0.0.1:{port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def open(self):
        threading.Thread(target=webbrowser.open, args=(self.url,), daemon=True).start()

    def log(self, message):
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        print(stamp, message, flush=True)
        if message.startswith("봇 누적"):  # 화면 위쪽에 이미 표시된다
            return
        if self.messages and self.messages[0]["text"] == message:
            self.messages.popleft()  # 같은 말이 1분마다 쌓이지 않게 시각만 바꾼다
        self.messages.appendleft({"time": stamp, "text": message})

    def snapshot(self):
        return {**self.data, "stopped": os.path.exists(self.stop_file), "log": list(self.messages)}

    def status(self, x, state, invested, today):
        """지금 왜 들고 있는지, 또는 왜 안 사고 있는지."""
        if x["held"]:
            return "보유 중"
        if x["signal"] is None:
            return "데이터 부족"
        if not x["signal"]:
            return "하락 추세라 안 삼"
        if x["symbol"] in state["stopped"]:
            return "손절·익절 후 쉬는 중"
        if x["symbol"] in state["no_buy"]:
            return "오늘 매수 거부됨"
        if today <= -self.cfg.max_daily_loss_usd:
            return "하루 손실 한도로 대기"
        if invested + self.cfg.order_usd > self.cfg.max_total_usd + 1e-9:
            return "상승 추세, 투자 한도로 대기"
        return "상승 추세, 매수 대기"

    def update(self, market, state):
        symbols, unrealized, invested = [], 0.0, 0.0
        for s, m in sorted(market.items()):
            closes = [c for _, c in m["rows"]]
            pos = state["positions"].get(s)
            held = None
            if pos:
                value = pos["qty"] * m["price"]
                held = {"qty": pos["qty"], "cost": pos["cost"], "value": value,
                        "average": pos["cost"] / pos["qty"], "profit": value - pos["cost"],
                        "stop": pos["cost"] / pos["qty"] * (1 - self.cfg.stop_loss_pct / 100),
                        "take": pos["cost"] / pos["qty"] * (1 + self.cfg.take_profit_pct / 100)}
                unrealized += held["profit"]
                invested += pos["cost"]
            symbols.append({"symbol": s, "name": NAMES.get(s, s), "price": m["price"], "signal": m["signal"], "held": held,
                            "dates": [d for d, _ in m["rows"]][-120:], "close": closes[-120:],
                            "fast": averages(closes, self.cfg.fast)[-120:],
                            "slow": averages(closes, self.cfg.slow)[-120:]})
        total = state["realized"] + unrealized
        for x in symbols:
            x["status"] = self.status(x, state, invested, total - state["day_start"])
        symbols.sort(key=lambda x: (x["held"] is None, not x["signal"]))
        self.data = {**self.data, "updated": time.time(), "symbols": symbols, "invested": invested,
                     "total": total, "realized": state["realized"], "unrealized": unrealized,
                     "today": total - state["day_start"], "trades": state["trades"][-100:][::-1],
                     "pending": state["pending"] is not None}
