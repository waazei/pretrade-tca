"""Token hết hạn giữa lúc kéo lịch sử → gia hạn rồi thử lại mã đó (lỗi 17/11: 22 mã HNX bị 401)."""
import time
from types import SimpleNamespace

import data.historical as hist
from data.storage import Storage


class FakeAuth:
    def __init__(self, seconds_left):
        self.token = SimpleNamespace(expires_at=time.time() + seconds_left, refresh_token_expires_at=0)
        self.refreshed = 0

    def refresh(self):
        self.refreshed += 1
        self.token = SimpleNamespace(expires_at=time.time() + 3600, refresh_token_expires_at=0)
        return self.token


def test_retry_after_401(tmp_path, monkeypatch):
    auth = FakeAuth(seconds_left=3000)
    calls = {"n": 0}

    def fake_ohlc(a, sym, tf, start, end):
        calls["n"] += 1
        if a.refreshed == 0:
            raise RuntimeError("API error 401 [401]: The token expired at '2026/11/17 08:09:32 UTC'")
        return []

    monkeypatch.setattr(hist, "fetch_ohlc", fake_ohlc)
    monkeypatch.setattr(hist, "fetch_daily_vwap", lambda *a, **k: [])
    st = Storage(tmp_path / "t.db")
    out = hist.fetch_history(auth, st, ["PVC"], intraday_days=3, daily_days=5)
    assert auth.refreshed == 1
    assert out["PVC"]["error"] is None


def test_refresh_before_expiry(tmp_path, monkeypatch):
    auth = FakeAuth(seconds_left=120)          # còn 2 phút → phải gia hạn trước khi gọi
    monkeypatch.setattr(hist, "fetch_ohlc", lambda *a, **k: [])
    monkeypatch.setattr(hist, "fetch_daily_vwap", lambda *a, **k: [])
    hist.fetch_history(auth, Storage(tmp_path / "t.db"), ["VIC"], intraday_days=1, daily_days=1)
    assert auth.refreshed == 1
