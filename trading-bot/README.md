# 미국주식 자동매매 봇 (토스증권용)

20일 평균이 60일 평균보다 높으면 매수, 낮아지면 매도합니다. Python 3.10 이상이면 되고 설치할 패키지는 없습니다.

**현재 상태:** 백테스트와 모의매매만 됩니다. 토스증권 연결은 아직 없어서 실제 주문은 나가지 않습니다.

## 사용법
`Date,Open,High,Low,Close` 열이 있는 수정주가 일봉 CSV를 준비합니다.

    python -m bot backtest data/SPY.csv
    python -m bot replay data/SPY.csv --symbol SPY
    python -m unittest discover -s tests -t .

`backtest`는 자금을 전부 투입한 비율로, `replay`는 실제 봇 엔진과 `order_usd` 금액으로 계산하므로 결과가 다릅니다.
환율, 세금, 배당은 반영하지 않습니다. `fee_pct`는 예시 값이므로 본인 계좌의 수수료로 바꾸세요.

## 안전장치 (`config.json`)
- `order_usd`: 한 번에 사는 금액
- `max_total_usd`: 봇이 투자하는 총액 한도
- `max_daily_loss_usd`: 하루 손실이 이만큼 되면 그날은 새로 사지 않음 (보유분을 팔지는 않음)
- `stop_loss_pct`: 매수가 대비 손절. 봇이 점검할 때만 작동하며, 급락 시 더 크게 잃을 수 있음
- 이 폴더에 `STOP` 파일을 만들면 매도와 손절을 포함한 모든 주문을 중지
- 봇이 직접 산 주식만 팔고, 주문 결과가 불확실하면 새 주문을 내지 않음
