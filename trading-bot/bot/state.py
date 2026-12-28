import json
import os


class State:
    """봇이 직접 산 수량만 기록한다. 기존 보유 주식은 봇이 팔지 않는다."""

    def __init__(self, path):
        self.path = path
        self.data = {"positions": {}, "pending": None, "stopped": [], "realized": 0.0,
                     "day": None, "day_start": 0.0, "last_pnl": 0.0, "no_buy": [],
                     "trades": []}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                self.data.update(json.load(f))

    def save(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
