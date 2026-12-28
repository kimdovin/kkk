# 미국주식 자동매매 봇 (토스증권용)

20일 평균이 60일 평균보다 높으면 매수, 낮아지면 매도합니다. Python 3.10 이상이면 되고 설치할 패키지는 없습니다.

토스증권 공식 Open API를 사용합니다. 토스에는 모의투자 서버가 없어서 모의매매는 실제 시세에 가상 체결로 처리합니다.

> 수익은 보장되지 않으며 원금을 잃을 수 있습니다. 실제 계좌 키로는 아직 시험하지 않았습니다.

## 준비
1. 토스증권 PC 웹 **설정 > Open API**에서 키를 발급받고, **허용 IP 관리**에 봇을 켤 컴퓨터의 공인 IP를 등록합니다.
2. `.env.example`을 `.env`로 복사해 키를 넣습니다. `.env`는 채팅이나 GitHub에 올리지 마세요.
3. 이 폴더에서 연결을 확인합니다. 주문은 나가지 않습니다.

       python -m bot check

   표시된 수수료를 `config.json`의 `fee_pct`에 넣습니다. 달러 매수 가능 금액도 확인하세요.

## 실행
    python -m bot run --loop            # 모의매매
    python -m bot run --live --loop     # 실거래 (실제 돈)

1분마다 점검하고 `Ctrl+C`로 끕니다. 토스 규칙상 소수점 주문은 **미국 정규장 시작부터 종료 1시간 전까지**만 되므로,
그 밖의 시간이나 컴퓨터가 꺼진 동안에는 매도와 손절도 작동하지 않습니다.
모의와 실거래의 기록은 `state/`에 따로 저장됩니다. `state/live.json`을 지우면 봇이 산 주식을 잊으니 지우지 마세요.

### 더블클릭으로 실행
- 윈도우: `check-windows.bat`(연결 확인), `paper-windows.bat`(모의매매)
- 맥: `check-mac.command`, `paper-mac.command`

처음 실행하면 키를 넣을 `.env` 파일이 열립니다. 저장한 뒤 다시 실행하세요. 실거래는 실수를 막기 위해 명령어로만 켭니다.
윈도우에서는 전원 설정에서 절전 모드를 꺼 두세요.

## 과거 데이터 검증
`Date,Open,High,Low,Close` 열이 있는 수정주가 일봉 CSV가 필요합니다.

    python -m bot backtest data/SPY.csv
    python -m bot replay data/SPY.csv --symbol SPY
    python -m unittest discover -s tests -t .

`backtest`는 자금을 전부 투입한 비율로, `replay`는 실제 봇 엔진과 `order_usd` 금액으로 계산하므로 결과가 다릅니다.
환율, 세금, 배당은 반영하지 않습니다.

## 주문 결과를 모를 때
통신이 끊겨 접수 여부가 불확실하면 봇이 멈춥니다. 토스 앱의 주문 내역을 확인한 뒤 하나를 실행하세요.

    python -m bot resolve --not-placed
    python -m bot resolve --filled 수량 평균가 수수료

## 안전장치 (`config.json`)
- `order_usd`: 한 번에 사는 금액
- `max_total_usd`: 봇이 투자하는 총액 한도
- `max_daily_loss_usd`: 하루 손실이 이만큼 되면 그날은 새로 사지 않음 (보유분을 팔지는 않음)
- `stop_loss_pct`: 매수가 대비 손절. 봇이 점검할 때만 작동하며, 급락 시 더 크게 잃을 수 있음
- 이 폴더에 `STOP` 파일을 만들면 매도와 손절을 포함한 모든 주문을 중지
- 봇이 직접 산 주식만 팔고, 주문 결과가 불확실하면 새 주문을 내지 않음
- 봇이 보유한 종목이 주식 분할되면 기록 수량이 맞지 않아 손절로 오인할 수 있습니다. 분할 전에 봇을 끄세요
