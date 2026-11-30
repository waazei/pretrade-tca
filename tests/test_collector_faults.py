"""Bộ thu không được mất dữ liệu khi SQLite ghi lỗi, và phải dừng gọn khi luồng realtime báo 'failed'."""
import threading
import time
from types import SimpleNamespace

import pytest

import data.collector as collector_mod
from data.collector import Collector


class FlakyStorage:
    """Giả lập SQLite: có thể làm hỏng insert_quotes / insert_trades / log_event theo ý muốn."""

    def __init__(self):
        self.quotes, self.trades, self.events = [], [], []
        self.fail_quotes = self.fail_trades = self.fail_log = False

    def insert_quotes(self, rows):
        if self.fail_quotes:
            raise RuntimeError("database is locked")
        self.quotes += rows
        return len(rows)

    def insert_trades(self, rows):
        if self.fail_trades:
            raise RuntimeError("database is locked")
        self.trades += rows
        return len(rows)

    def log_event(self, kind, detail=""):
        if self.fail_log:
            raise RuntimeError("database is locked")
        self.events.append(kind)


def _fill(c: Collector, n_quotes: int, n_trades: int, start: int = 0):
    with c._lock:
        c._buf["quote"] += [{"i": start + i} for i in range(n_quotes)]
        c._buf["trade"] += [{"i": start + i} for i in range(n_trades)]


def test_failed_insert_keeps_batch_and_retries():
    st = FlakyStorage()
    c = Collector(st)
    _fill(c, 3, 2)
    st.fail_quotes = True
    with pytest.raises(RuntimeError):
        c.flush()
    assert c.pending == 5 and st.quotes == [] and st.trades == []
    _fill(c, 1, 1, start=100)               # tin mới đến trong lúc DB lỗi
    st.fail_quotes = False
    c.flush()
    assert [r["i"] for r in st.quotes] == [0, 1, 2, 100]
    assert [r["i"] for r in st.trades] == [0, 1, 100]
    assert c.pending == 0 and c.written == {"quotes": 4, "trades": 3}


def test_quotes_ok_trades_fail_keeps_only_trades():
    st = FlakyStorage()
    c = Collector(st)
    _fill(c, 2, 2)
    st.fail_trades = True
    with pytest.raises(RuntimeError):
        c.flush()
    assert len(st.quotes) == 2 and c.pending == 2      # quote đã commit thì không bị ghi lặp
    st.fail_trades = False
    c.flush()
    assert len(st.quotes) == 2 and len(st.trades) == 2 and c.pending == 0


def test_log_failure_does_not_kill_writer_thread():
    """Khi DB lỗi, ghi nhật ký db_error cũng lỗi — luồng ghi vẫn phải sống và ghi bù khi DB phục hồi."""
    st = FlakyStorage()
    c = Collector(st, flush_every=0.02)
    st.fail_quotes = st.fail_log = True
    t = threading.Thread(target=c._flush_loop, daemon=True)
    t.start()
    _fill(c, 5, 0)
    time.sleep(0.15)
    assert t.is_alive() and st.quotes == [] and c.db_failures > 0
    st.fail_quotes = st.fail_log = False
    time.sleep(0.15)
    c._stop.set()
    t.join(1)
    assert len(st.quotes) == 5 and "db_recovered" in st.events


def test_pending_cap_drops_oldest_and_counts_lost(monkeypatch):
    monkeypatch.setattr(Collector, "MAX_PENDING", 3)
    st = FlakyStorage()
    c = Collector(st)
    st.fail_quotes = True
    _fill(c, 5, 0)
    with pytest.raises(RuntimeError):
        c.flush()
    assert c.lost == 2 and [r["i"] for r in c._pending["quote"]] == [2, 3, 4]   # giữ tin mới nhất
    st.fail_quotes = False
    c.finalize()
    assert [r["i"] for r in st.quotes] == [2, 3, 4] and "stop" in st.events


def test_stream_failed_stops_collector_early(monkeypatch):
    """SDK báo 'failed' (vd. cần OTP mới) → bộ thu dừng ngay, ghi stream_failed, không chờ tới giờ đóng cửa."""
    from ssi_api.client import StreamFailed

    def fake_stream(auth, symbols, handler, until, on_event=None, token_path=None, stop=None):
        handler("trade", {})            # một tin bị loại (thiếu trường) để chứng minh luồng đã chạy
        raise StreamFailed("Push-approval required")

    monkeypatch.setattr(collector_mod, "run_stream", fake_stream)
    st = FlakyStorage()
    c = Collector(st, flush_every=0.05)
    t0 = time.monotonic()
    c.run(None, ["AAA"], until=lambda: False)
    assert time.monotonic() - t0 < 2
    assert c.failed and "stream_failed" in st.events and st.events[-1] == "stop"


class _FakeSvc:
    """Dịch vụ streaming giả: khi connect() phát lần lượt các sự kiện kết nối cho trước."""

    def __init__(self, states):
        self.states, self.disconnected = states, False
        self.on_connection = None
        self.on_data = None

    def connect(self):
        for st in self.states:
            self.on_connection(SimpleNamespace(state=st, reconnect_count=0, error="cần OTP mới" if st == "failed" else None))

    def subscribe_symbol_trade(self, symbols):
        pass

    def subscribe_symbol_quote(self, symbols):
        pass

    def disconnect(self):
        self.disconnected = True


def _patch_sdk(monkeypatch, svc):
    import ssi_api.client as client
    monkeypatch.setattr(client, "_sdk", lambda: SimpleNamespace(Stream=lambda auth: SimpleNamespace(streaming=svc)))
    return client


def test_run_stream_raises_on_failed_state(monkeypatch):
    pytest.importorskip("ssi_sdk")
    svc = _FakeSvc(["connected", "failed"])
    client = _patch_sdk(monkeypatch, svc)
    events = []
    t0 = time.monotonic()
    with pytest.raises(client.StreamFailed, match="OTP"):
        client.run_stream(SimpleNamespace(token=SimpleNamespace(access_token="a")), ["AAA"], lambda k, m: None,
                          until=lambda: False, on_event=lambda e, d: events.append(e))
    assert time.monotonic() - t0 < 4 and svc.disconnected
    assert "stream_failed" in events


def test_run_stream_logs_data_gap_on_reconnect(monkeypatch):
    pytest.importorskip("ssi_sdk")
    svc = _FakeSvc(["connected", "disconnected", "reconnected"])
    client = _patch_sdk(monkeypatch, svc)
    events = []
    client.run_stream(SimpleNamespace(token=SimpleNamespace(access_token="a")), ["AAA"], lambda k, m: None,
                      until=lambda: True, on_event=lambda e, d: events.append((e, d)))
    gaps = [d for e, d in events if e == "data_gap"]
    assert len(gaps) == 1 and gaps[0].startswith("seconds=")


# ------------------------------------------------------------------ trạng thái hiển thị trên giao diện
def _status(events, last_quote):
    import pandas as pd
    lg = pd.DataFrame(events, columns=["ts", "event", "detail"]).iloc[::-1].reset_index(drop=True)   # mới nhất trước
    return {"log": lg, "quotes": {"last_ts": last_quote}, "trades": {"last_ts": None}}


def test_status_requires_fresh_data_not_just_heartbeat():
    from datetime import datetime
    from data.cleaning import TZ
    from data.status import collector_state
    now = datetime(2026, 11, 23, 10, 0, 0, tzinfo=TZ)
    base = [("2026-11-23T08:50:00+07:00", "start", ""), ("2026-11-23T09:59:30+07:00", "heartbeat", "")]
    assert collector_state(_status(base, "2026-11-23T09:59:50+07:00"), now)[0] == "live"
    # heartbeat vẫn đều nhưng tin cuối cách 20 phút → KHÔNG được báo "đang nhận"
    st, txt = collector_state(_status(base, "2026-11-23T09:40:00+07:00"), now)
    assert st == "idle" and "20 phút" in txt
    failed = base + [("2026-11-23T09:59:40+07:00", "stream_failed", "cần OTP mới")]
    assert collector_state(_status(failed, "2026-11-23T09:59:50+07:00"), now)[0] == "failed"
    stopped = base + [("2026-11-23T09:59:45+07:00", "stop", "")]
    assert collector_state(_status(stopped, "2026-11-23T09:59:50+07:00"), now)[0] == "stopped"
    # lỗi của lần chạy TRƯỚC không ảnh hưởng lần chạy mới
    rerun = failed + [("2026-11-23T09:59:55+07:00", "start", "")]
    assert collector_state(_status(rerun, "2026-11-23T09:59:58+07:00"), now)[0] == "live"
    assert collector_state({"log": None}, now)[0] == "none"
    # sự kiện kéo lịch sử sau giờ đóng cửa không làm sai thời điểm dừng
    after = stopped + [("2026-11-23T15:20:00+07:00", "daily_done", ""), ("2026-11-24T00:05:00+07:00", "spread_recomputed", "")]
    st, txt = collector_state(_status(after, "2026-11-23T09:59:50+07:00"), now.replace(day=24))
    assert st == "stopped" and "09:59 23/11" in txt


def test_storage_status_keeps_collector_events_despite_noise(tmp_path):
    """23 lần history_error sau phiên không được đẩy sự kiện 'stop' của bộ thu ra khỏi cửa sổ đọc."""
    from data.storage import Storage
    st = Storage(tmp_path / "s.db")
    st.log_event("start"); st.log_event("stop")
    for _ in range(30):
        st.log_event("history_error", "x")
    assert list(st.status()["log"]["event"]) == ["stop", "start"]
