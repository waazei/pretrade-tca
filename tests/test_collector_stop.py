"""Bộ thu phải dừng đúng giờ, kể cả khi luồng streaming bị treo (sự cố 19/11: chạy quá 15:05)."""
import threading
import time
from types import SimpleNamespace

import data.collector as collector_mod
from data.collector import Collector, run_supervised


class FakeStorage:
    def __init__(self):
        self.events = []
        self.quotes = []
        self.trades = []

    def log_event(self, kind, detail=""):
        self.events.append(kind)

    def insert_quotes(self, rows):
        self.quotes += rows
        return len(rows)

    def insert_trades(self, rows):
        self.trades += rows
        return len(rows)


def _deadline(seconds):
    end = time.monotonic() + seconds
    return lambda: time.monotonic() >= end


def test_supervised_stops_cleanly_when_stream_respects_stop(monkeypatch):
    def fake_stream(auth, symbols, handler, until, on_event=None, token_path=None, stop=None):
        while not until() and not stop.wait(0.05):
            pass

    monkeypatch.setattr(collector_mod, "run_stream", fake_stream)
    st = FakeStorage()
    t0 = time.monotonic()
    ok = run_supervised(Collector(st, flush_every=0.05), None, ["AAA"], _deadline(0.3), poll_s=0.05, grace_s=2)
    assert ok
    assert time.monotonic() - t0 < 2
    assert st.events.count("stop") == 1


def test_supervised_moves_on_when_stream_hangs(monkeypatch):
    release = threading.Event()

    def hung_stream(auth, symbols, handler, until, on_event=None, token_path=None, stop=None):
        handler("trade", {"x": 1})
        release.wait(30)  # bỏ qua cả until lẫn stop — như luồng bị treo

    monkeypatch.setattr(collector_mod, "run_stream", hung_stream)
    monkeypatch.setattr(collector_mod, "normalize_trade", lambda msg: {"symbol": "AAA"})
    st = FakeStorage()
    t0 = time.monotonic()
    ok = run_supervised(Collector(st, flush_every=10), None, ["AAA"], _deadline(0.2), poll_s=0.05, grace_s=0.3)
    release.set()
    assert not ok
    assert time.monotonic() - t0 < 3
    assert "stop_timeout" in st.events and st.events.count("stop") == 1
    assert st.trades == [{"symbol": "AAA"}]  # tin trong bộ đệm vẫn được ghi


def test_run_stream_exits_on_until_without_sdk_wait(monkeypatch):
    import ssi_api.client as client

    class FakeSvc:
        disconnected = False

        def connect(self):
            pass

        def subscribe_symbol_trade(self, symbols):
            pass

        def subscribe_symbol_quote(self, symbols):
            pass

        def wait(self, timeout_ms=None):
            raise AssertionError("không được gọi svc.wait (có thể treo)")

        def disconnect(self):
            FakeSvc.disconnected = True

    fake_sdk = SimpleNamespace(Stream=lambda auth: SimpleNamespace(streaming=FakeSvc()))
    monkeypatch.setattr(client, "_sdk", lambda: fake_sdk)
    auth = SimpleNamespace(token=SimpleNamespace(access_token="a"))
    t0 = time.monotonic()
    client.run_stream(auth, ["AAA"], lambda k, m: None, _deadline(0.1))
    assert FakeSvc.disconnected and time.monotonic() - t0 < 4

    stop = threading.Event()
    threading.Timer(0.1, stop.set).start()
    t0 = time.monotonic()
    client.run_stream(auth, ["AAA"], lambda k, m: None, lambda: False, stop=stop)
    assert time.monotonic() - t0 < 4
