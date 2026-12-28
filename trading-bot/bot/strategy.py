def strength(closes, fast, slow):
    """단기 평균이 장기 평균보다 얼마나 높은지(비율). 데이터가 부족하면 None."""
    if len(closes) < slow:
        return None
    return (sum(closes[-fast:]) / fast) / (sum(closes[-slow:]) / slow) - 1


def want_long(closes, fast, slow):
    """상승 추세면 True. 데이터가 부족하면 None(판단 보류)."""
    value = strength(closes, fast, slow)
    return None if value is None else value > 0
