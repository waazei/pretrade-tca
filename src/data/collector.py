"""Bộ thu realtime: nhận trade/quote từ SSI v3 → chuẩn hóa → đệm → ghi SQLite theo lô mỗi 2 giây.

Giám sát qua bảng collector_log: start / heartbeat (mỗi 60s) / connection / db_error / stop.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Callable

from ssi_api.client import run_stream

from .cleaning import normalize_quote, normalize_trade
from .storage import Storage

log = logging.getLogger(__name__)


class Collector:
    LATE_WARN_SECONDS = 30  # tin cũ hơn 30s so với lúc nhận → đếm "đến muộn"
    STALE_WARN_SECONDS = 120  # không có tin nào 2 phút trong giờ giao dịch → cảnh báo

    def __init__(self, storage: Storage, flush_every: float = 2.0):
        self.storage = storage
        self.flush_every = flush_every
        self._buf: dict[str, list[dict]] = {"quote": [], "trade": []}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.received = 0
        self.dropped = 0
        self.late = 0
        self.written = {"quotes": 0, "trades": 0}
        self.dropped_by = {"quote": 0, "trade": 0}
        self._samples_logged = {"quote": 0, "trade": 0}
        self._last_msg = time.time()

    # ------------------------------------------------------------ nhận tin
    def handle(self, kind: str, msg: dict) -> None:
        self.received += 1
        self._last_msg = time.time()
        rec = normalize_trade(msg) if kind == "trade" else normalize_quote(msg)
        if rec is None:
            self.dropped += 1
            self.dropped_by[kind] += 1
            if self._samples_logged[kind] < 3:   # lưu vài mẫu tin bị loại để chẩn đoán định dạng
                self._samples_logged[kind] += 1
                try:
                    self.storage.log_event(f"dropped_{kind}", json.dumps(msg, ensure_ascii=False, default=str)[:1500])
                except Exception:  # noqa: BLE001
                    pass
            return
        if rec.pop("late_seconds", 0) > self.LATE_WARN_SECONDS:
            self.late += 1
        with self._lock:
            self._buf[kind].append(rec)

    def flush(self) -> None:
        with self._lock:
            quotes, trades = self._buf["quote"], self._buf["trade"]
            self._buf = {"quote": [], "trade": []}
        self.written["quotes"] += self.storage.insert_quotes(quotes)
        self.written["trades"] += self.storage.insert_trades(trades)

    def _flush_loop(self) -> None:
        last_report = time.time()
        while not self._stop.is_set():
            time.sleep(self.flush_every)
            try:
                self.flush()
            except Exception as exc:  # noqa: BLE001
                log.exception("Ghi DB lỗi: %s", exc)
                self.storage.log_event("db_error", str(exc))
            if time.time() - last_report >= 60:
                last_report = time.time()
                idle = time.time() - self._last_msg
                msg = (f"received={self.received} written={self.written} dropped={self.dropped_by} "
                       f"late={self.late} idle={idle:.0f}s")
                if idle > self.STALE_WARN_SECONDS:
                    log.warning("Không nhận được tin %.0fs — kiểm tra kết nối/giờ giao dịch", idle)
                log.info(msg)
                self.storage.log_event("heartbeat", msg)

    # ------------------------------------------------------------ chạy
    def run(self, auth, symbols: list[str], until: Callable[[], bool], token_path=None) -> None:
        self.storage.log_event("start", f"symbols={symbols}")
        flusher = threading.Thread(target=self._flush_loop, daemon=True)
        flusher.start()
        try:
            run_stream(auth, symbols, self.handle, until,
                       on_event=lambda ev, detail: self.storage.log_event(ev, detail), token_path=token_path)
        except KeyboardInterrupt:
            log.info("Dừng theo yêu cầu người dùng.")
        except Exception as exc:  # noqa: BLE001
            log.exception("Streaming lỗi: %s", exc)
            self.storage.log_event("stream_error", str(exc))
        finally:
            self._stop.set()
            self.flush()
            summary = f"received={self.received} written={self.written} dropped={self.dropped} late={self.late}"
            self.storage.log_event("stop", summary)
            log.info("Đã dừng. %s", summary)
