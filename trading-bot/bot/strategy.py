def want_long(closes, fast, slow):
    """단기 평균 > 장기 평균이면 True. 데이터가 부족하면 None(판단 보류)."""
    if len(closes) < slow:
        return None
    return sum(closes[-fast:]) / fast > sum(closes[-slow:]) / slow
