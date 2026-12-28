"""토스증권 Open API 클라이언트 (공식 명세 1.2.32 기준)."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal

from .broker import Fill, OrderRejected

BASE = "https://openapi.tossinvest.com"
TERMINAL = {"FILLED", "CANCELED", "REJECTED", "REPLACED"}


class ApiError(RuntimeError):
    def __init__(self, status, code, message, request_id=None):
        super().__init__(f"토스 API 오류 {status} {code}: {message} (requestId={request_id})")
        self.status, self.code = status, code


def _http(method, url, headers, body):
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


class Toss:
    def __init__(self, client_id, client_secret, account=None, http=_http, sleep=time.sleep):
        self.client_id, self.client_secret = client_id, client_secret
        self.account, self.http, self.sleep = account, http, sleep
        self.token, self.expires = None, 0.0

    def _login(self):
        body = urllib.parse.urlencode({"grant_type": "client_credentials",
                                       "client_id": self.client_id,
                                       "client_secret": self.client_secret}).encode()
        status, _, raw = self.http("POST", BASE + "/oauth2/token",
                                   {"Content-Type": "application/x-www-form-urlencoded"}, body)
        data = self._json(raw)
        if status != 200:
            hint = {401: "client_id와 client_secret을 확인하세요",
                    403: "토스증권 PC 웹 설정 > Open API > 허용 IP 관리에 이 컴퓨터의 IP를 등록하세요"}
            raise ApiError(status, "login-failed",
                           hint.get(status) or data.get("error_description"))
        self.token = data["access_token"]
        self.expires = time.time() + data["expires_in"] - 60

    @staticmethod
    def _json(raw):
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    def call(self, method, path, params=None, body=None, account=True):
        url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
        for attempt in range(4):
            if not self.token or time.time() >= self.expires:
                self._login()
            headers = {"Authorization": "Bearer " + self.token}
            if account:
                headers["X-Tossinvest-Account"] = str(self.account)
            if body is not None:
                headers["Content-Type"] = "application/json"
            status, rh, raw = self.http(method, url, headers,
                                        None if body is None else json.dumps(body).encode())
            data = self._json(raw)
            if status == 200:
                if "result" not in data:
                    raise ApiError(status, "bad-response", "result 없음")
                return data["result"]
            if status == 401 and attempt == 0:
                self.token = None  # 인증 실패는 처리 전 거부이므로 다시 보내도 안전하다
                continue
            if status == 429 and method == "GET" and attempt < 3:
                wait = {k.lower(): v for k, v in rh.items()}.get("retry-after", "1")
                self.sleep(min(int(wait) if wait.isdigit() else 1, 30))
                continue
            err = data.get("error")
            err = err if isinstance(err, dict) else {}
            raise ApiError(status, err.get("code"), err.get("message"), err.get("requestId"))

    def select_account(self):
        seqs = [str(a["accountSeq"]) for a in self.call("GET", "/api/v1/accounts", account=False)]
        if self.account:
            if str(self.account) not in seqs:
                raise ValueError(f"TOSS_ACCOUNT_SEQ가 계좌 목록에 없습니다: {seqs}")
        elif len(seqs) == 1:
            self.account = seqs[0]
        else:
            raise ValueError(f"TOSS_ACCOUNT_SEQ를 지정하세요. 가능한 값: {seqs}")

    def session(self, now=None):
        """소수점 주문이 가능한 시간이면 (오늘, 직전 거래일), 아니면 None."""
        now = now or datetime.now(timezone.utc)
        cal = self.call("GET", "/api/v1/market-calendar/US", account=False)
        regular = cal["today"].get("regularMarket")
        if not regular:
            return None
        start = datetime.fromisoformat(regular["startTime"])
        end = datetime.fromisoformat(regular["endTime"]) - timedelta(hours=1)
        if not start <= now < end:
            return None
        return cal["today"]["date"], cal["previousBusinessDay"]["date"]

    def history(self, symbol, count):
        """수정 종가 [(날짜, 종가)], 오래된 순. 장중이면 마지막은 진행 중인 봉이다."""
        page = self.call("GET", "/api/v1/candles", {
            "symbol": symbol, "interval": "1d", "count": count, "adjusted": "true"},
            account=False)
        return sorted((c["timestamp"][:10], float(c["closePrice"])) for c in page["candles"])

    def closes(self, symbol, today, previous, count):
        """마감된 종가(오래된 순). 직전 거래일 봉이 없으면 빈 목록(신호 보류)."""
        done = [r for r in self.history(symbol, count + 1) if r[0] < today]
        if not done or done[-1][0] != previous:
            return []
        return [c for _, c in done]

    def price(self, symbol):
        rows = self.call("GET", "/api/v1/prices", {"symbols": symbol}, account=False)
        for row in rows:
            if row["symbol"] == symbol and row["currency"] == "USD":
                return float(row["lastPrice"])
        raise ValueError(f"미국 주식 현재가를 찾지 못했습니다: {symbol}")

    def buying_power(self):
        return float(self.call("GET", "/api/v1/buying-power", {"currency": "USD"})["cashBuyingPower"])

    def commission_pct(self):
        for row in self.call("GET", "/api/v1/commissions"):
            if row["marketCountry"] == "US":
                return float(row["commissionRate"]) * 100
        return None

    def submit(self, side, symbol, amount, client_id):
        body = {"clientOrderId": client_id, "symbol": symbol, "side": side.upper(),
                "orderType": "MARKET"}
        if side == "buy":
            body["orderAmount"] = format(Decimal(str(amount)).quantize(Decimal("0.01"), ROUND_DOWN), "f")
        else:
            qty = Decimal(format(amount, ".9f")).quantize(Decimal("0.000001"), ROUND_DOWN)
            sellable = Decimal(self.call("GET", "/api/v1/sellable-quantity",
                                         {"symbol": symbol})["sellableQuantity"])
            if qty <= 0 or sellable < qty:
                raise OrderRejected(f"{symbol} 판매 가능 {sellable}주 < 봇 기록 {qty}주. "
                                    "직접 매도했거나 주식 분할이 있었는지 확인하세요")
            body["quantity"] = format(qty, "f")
        try:
            return self.call("POST", "/api/v1/orders", body=body)["orderId"]
        except ApiError as e:
            if e.status in (400, 401, 403, 404, 422, 429) or e.code == "opposite-pending-order-exists":
                raise OrderRejected(str(e)) from e
            raise  # 5xx 등은 접수 여부를 알 수 없다

    def wait(self, order_id, tries=15):
        for i in range(tries):
            if i:
                self.sleep(2)
            o = self.call("GET", "/api/v1/orders/" + urllib.parse.quote(order_id, safe=""))
            if o["status"] in TERMINAL:
                x = o["execution"]
                qty = float(x["filledQuantity"])
                if not qty:
                    return Fill(0.0, 0.0)
                return Fill(qty, float(x["averageFilledPrice"]),
                            float(x["commission"] or 0) + float(x["tax"] or 0))
        return None
