"""Nguồn realtime cho giao diện: giữ bản mới nhất mỗi mã, lọc theo ngày, tự kết nối lại khi hỏng."""
import pandas as pd

from data.live_feed import RETRY_AFTER_S, LiveFeed


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class FakeSvc:
    def __init__(self, fail=False):
        self.fail, self.subs, self.disconnected = fail, [], False

    def connect(self):
        if self.fail:
            raise ConnectionError("boom")

    def subscribe_symbol_trade(self, s):
        self.subs.append(("trade", list(s)))

    def subscribe_symbol_quote(self, s):
        self.subs.append(("quote", list(s)))

    def unsubscribe_symbol_trade(self, s):
        self.subs.append(("-trade", list(s)))

    def unsubscribe_symbol_quote(self, s):
        self.subs.append(("-quote", list(s)))

    def disconnect(self):
        self.disconnected = True


def _quote(sym, t, bid, ask):
    return {"symbol": sym, "trading_time": t, "bid_prices": [bid, bid - 50, bid - 100],
            "bid_volumes": [1000, 2000, 3000], "ask_prices": [ask, ask + 50, ask + 100], "ask_volumes": [900, 800, 700]}


def test_keeps_latest_quote_and_trade_per_symbol():
    clock = FakeClock()
    feed = LiveFeed(FakeSvc, ["tcb", "pow"], clock)
    feed.start()
    assert feed.state == "connected"
    feed.handle("quote", _quote("TCB", "2026-11-30T09:20:01+07:00", 20_700, 20_750))
    clock.t += 5
    feed.handle("quote", _quote("TCB", "2026-11-30T09:20:06+07:00", 20_750, 20_800))
    feed.handle("trade", {"symbol": "TCB", "trading_time": "2026-11-30T09:20:07+07:00", "price": 20_800,
                          "quantity": 500, "total_volume": 1_234_500, "side": "B"})
    q = feed.quote("TCB", "2026-11-30")
    assert q["bid_px1"] == 20_750 and q["ask_px1"] == 20_800
    assert feed.trade("TCB")["last_price"] == 20_800 and feed.trade("POW") is None
    assert feed.quote("TCB", "2026-11-27") is None                 # bản của ngày khác không dùng
    df = feed.quote_frame("TCB")
    assert len(df) == 1 and isinstance(df["ts"].iloc[0], pd.Timestamp) and "_at" not in df
    assert feed.is_fresh(q) and feed.n_msgs == 3
    clock.t += 1000
    assert not feed.is_fresh(feed.quote("TCB"))


def test_bad_messages_are_ignored():
    feed = LiveFeed(FakeSvc, ["TCB"], FakeClock())
    feed.handle("quote", {"symbol": "TCB"})
    feed.handle("trade", {"symbol": "TCB", "trading_time": "2026-11-30T09:20:07+07:00", "price": "ATO"})
    assert feed.quote("TCB") is None and feed.trade("TCB") is None and feed.n_msgs == 0


def test_failed_connection_retries_after_delay():
    clock = FakeClock()
    attempts = []

    def opener():
        svc = FakeSvc(fail=len(attempts) == 0)
        attempts.append(svc)
        return svc

    feed = LiveFeed(opener, ["TCB"], clock)
    feed.start()
    assert feed.state == "failed" and "boom" in feed.error
    feed.ensure_alive()
    assert len(attempts) == 1                                     # chưa đủ thời gian chờ
    clock.t += RETRY_AFTER_S
    feed.ensure_alive()
    assert len(attempts) == 2 and feed.state == "connected"
    assert ("quote", ["TCB"]) in attempts[1].subs


def test_watch_subscribes_one_symbol_at_a_time_and_caps_the_list():
    svc = FakeSvc()
    feed = LiveFeed(lambda: svc, None, FakeClock())
    feed.start()
    assert svc.subs == []                                          # chưa đăng ký gì khi chưa chọn mã
    for sym in ["TCB", "TCB", "POW", "VIC", "SSI", "HPG", "FPT"]:
        feed.watch(sym)
    assert ("quote", ["TCB"]) in svc.subs and svc.subs.count(("quote", ["TCB"])) == 1
    assert feed.symbols == ["POW", "VIC", "SSI", "HPG", "FPT"]      # giữ tối đa 5 mã gần nhất
    assert ("-quote", ["TCB"]) in svc.subs


def test_quote_cache_survives_restart(tmp_path):
    from data.live_feed import LiveFeed
    clock = [1000.0]
    q = {"symbol": "TCB", "trading_time": "2026-11-30T14:44:59+07:00",
         "bid_prices": [20750, 20700, 20650], "bid_volumes": [5000, 8000, 9000],
         "ask_prices": [20800, 20850, 20900], "ask_volumes": [4000, 7000, 12000]}
    f1 = LiveFeed(lambda: None, clock=lambda: clock[0], cache_path=tmp_path / "c.db")
    f1.handle("quote", q)
    clock[0] += 1
    f1.handle("quote", {**q, "bid_volumes": [6000, 8000, 9000]})   # trong 3 giây: chưa ghi
    f1.flush_cache()                                                # ghi bản mới nhất
    f2 = LiveFeed(lambda: None, clock=lambda: clock[0] + 3600, cache_path=tmp_path / "c.db")
    fr = f2.quote_frame("TCB")
    assert not fr.empty and float(fr["bid_vol1"].iloc[0]) == 6000
    assert str(fr["ts"].iloc[0].date()) == "2026-11-30"
    assert not f2.is_fresh(f2.quote("TCB"))                        # ảnh chụp cũ, không gọi là realtime
