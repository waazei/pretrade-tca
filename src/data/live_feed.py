"""Nguồn realtime cho giao diện: một kết nối WebSocket SSI dùng chung, giữ sổ lệnh và lệnh khớp MỚI NHẤT của mỗi mã.

Khác bộ thu (data.collector): không ghi cơ sở dữ liệu thị trường (market.db), chỉ giữ bản mới nhất trong bộ nhớ
để giao diện đọc. Sổ lệnh mới nhất của mỗi mã được lưu thêm vào một tệp đệm nhỏ (live_cache.db) để ngoài giờ giao
dịch hoặc khi khởi động lại vẫn hiện được ảnh chụp realtime gần nhất.
Đăng nhập không cần OTP (API dữ liệu thị trường). Mỗi API key chỉ có một phiên: không chạy run_daily/fetch_history
cùng lúc với giao diện.
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from typing import Any, Callable

import pandas as pd

from .cleaning import normalize_quote, normalize_trade

log = logging.getLogger(__name__)

MAX_WATCH = 5            # số mã theo dõi cùng lúc (máy chủ từ chối đăng ký cả rổ với phiên không OTP)
RETRY_AFTER_S = 60       # kết nối hỏng → thử lại sau chừng này giây
FRESH_S = 120            # tin cũ hơn chừng này giây không còn coi là "realtime"
CACHE_EVERY_S = 3        # ghi tệp đệm sổ lệnh tối đa một lần mỗi chừng này giây cho mỗi mã


class QuoteCache:
    """Sổ lệnh realtime mới nhất của mỗi mã, lưu trong SQLite (một dòng/mã)."""

    def __init__(self, path):
        self.path = str(path)
        with sqlite3.connect(self.path) as con:
            con.execute("CREATE TABLE IF NOT EXISTS last_quote (symbol TEXT PRIMARY KEY, trading_date TEXT, "
                        "ts TEXT, saved_at REAL, payload TEXT)")

    def save(self, rec: dict, saved_at: float) -> None:
        body = {k: v for k, v in rec.items() if k != "_at"}
        with sqlite3.connect(self.path, timeout=2) as con:
            con.execute("INSERT OR REPLACE INTO last_quote VALUES (?,?,?,?,?)",
                        (rec["symbol"], rec.get("trading_date"), str(rec.get("ts")), saved_at,
                         json.dumps(body, default=str)))

    def load(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        with sqlite3.connect(self.path, timeout=2) as con:
            for sym, saved_at, payload in con.execute("SELECT symbol, saved_at, payload FROM last_quote"):
                try:
                    rec = json.loads(payload)
                except ValueError:
                    continue
                rec["_at"] = float(saved_at or 0)
                out[sym] = rec
        return out


def _install_raw_frames() -> None:
    """Giữ khung tin gốc của server trên model SDK (normalize_trade cần để khôi phục trường SDK đọc thiếu)."""
    import ssi_sdk.services.streaming as _sm  # noqa: PLC0415
    if getattr(_sm._parse_data_message, "_keeps_raw", False):
        return
    orig = _sm._parse_data_message

    def _parse_keep_raw(frame):
        m = orig(frame)
        try:
            m._raw = frame.get("data", frame) if isinstance(frame, dict) else frame
        except AttributeError:
            pass
        return m
    _parse_keep_raw._keeps_raw = True
    _sm._parse_data_message = _parse_keep_raw


class LiveFeed:
    def __init__(self, open_service: Callable[[], Any], symbols: list[str] | None = None,
                 clock: Callable[[], float] = time.time, cache_path=None):
        self._open = open_service
        self.symbols = [s.upper() for s in (symbols or [])][-MAX_WATCH:]
        self._clock = clock
        self._lock = threading.Lock()
        self._quotes: dict[str, dict] = {}
        self._trades: dict[str, dict] = {}
        self._svc = None
        self.state = "idle"            # idle | connected | failed
        self.error: str | None = None
        self.failed_at: float | None = None
        self.last_msg_at: float | None = None
        self.n_msgs = 0
        self.n_by_kind = {"quote": 0, "trade": 0}
        self.n_bad = {"quote": 0, "trade": 0}
        self.last_bad: dict[str, str] = {}
        self._cache, self._cached_at = None, {}
        if cache_path is not None:
            try:
                self._cache = QuoteCache(cache_path)
                loaded = self._cache.load()                 # ảnh chụp realtime gần nhất từ lần chạy trước
                self._cached_at = {k: v["_at"] for k, v in loaded.items()}
                for v in loaded.values():
                    v["_at"] = 0.0                          # chưa nhận lại tin mới thì không coi là realtime
                self._quotes.update(loaded)
            except Exception as exc:  # noqa: BLE001 — tệp đệm hỏng không được làm sập giao diện
                log.warning("Không dùng được tệp đệm sổ lệnh: %s", exc)
                self._cache = None

    # ---------------------------------------------------------------- kết nối
    def start(self) -> None:
        from ssi_api.client import connection_state, message_kind, to_plain  # noqa: PLC0415
        try:
            try:
                _install_raw_frames()
            except Exception:  # noqa: BLE001 — không có khung gốc vẫn chạy được
                pass
            svc = self._open()

            def _on_data(msg):
                kind = message_kind(msg)
                if kind == "other":
                    return
                plain = to_plain(msg)
                raw = getattr(msg, "_raw", None)
                if isinstance(raw, dict):
                    plain["_raw"] = raw
                self.handle(kind, plain)

            def _on_state(evt):
                st = connection_state(evt)
                if st == "failed":
                    self._fail(str(getattr(evt, "error", None) or evt))
                elif st in ("connected", "reconnected"):
                    self.state = "connected"

            svc.on_data = _on_data
            try:
                svc.on_connection = _on_state
            except AttributeError:
                pass
            svc.connect()
            if self.symbols:
                svc.subscribe_symbol_trade(self.symbols)
                svc.subscribe_symbol_quote(self.symbols)
            self._svc, self.state, self.error = svc, "connected", None
            log.info("Nguồn realtime: đã kết nối, theo dõi %s.", ", ".join(self.symbols) or "chưa có mã")
        except Exception as exc:  # noqa: BLE001
            self._fail(str(exc))

    def _fail(self, error: str) -> None:
        self.state, self.error, self.failed_at = "failed", error, self._clock()
        log.warning("Nguồn realtime lỗi: %s", error)

    def watch(self, symbol: str) -> None:
        """Theo dõi thêm một mã (mã đang xem trên giao diện); giữ tối đa MAX_WATCH mã, bỏ mã cũ nhất."""
        sym = symbol.upper()
        if sym in self.symbols:
            return
        self.symbols.append(sym)
        drop = self.symbols[:-MAX_WATCH]
        self.symbols = self.symbols[-MAX_WATCH:]
        svc = self._svc
        if svc is None or self.state != "connected":
            return
        try:
            svc.subscribe_symbol_trade([sym])
            svc.subscribe_symbol_quote([sym])
            if drop:
                svc.unsubscribe_symbol_trade(drop)
                svc.unsubscribe_symbol_quote(drop)
        except Exception as exc:  # noqa: BLE001
            self._fail(f"không đăng ký được {sym}: {exc}")

    def ensure_alive(self) -> None:
        """Gọi mỗi lần trang chạy: kết nối hỏng quá RETRY_AFTER_S giây thì mở lại."""
        if self.state == "failed" and (self.failed_at is None or self._clock() - self.failed_at >= RETRY_AFTER_S):
            self.close()
            self.start()

    def close(self) -> None:
        svc, self._svc = self._svc, None
        if svc is not None:
            try:
                svc.disconnect()
            except Exception:  # noqa: BLE001
                pass
        if self.state != "failed":
            self.state = "idle"

    # ---------------------------------------------------------------- dữ liệu
    def handle(self, kind: str, msg: dict) -> None:
        rec = normalize_trade(msg) if kind == "trade" else normalize_quote(msg)
        if rec is None:
            self.n_bad[kind] = self.n_bad.get(kind, 0) + 1
            if kind not in self.last_bad:                     # giữ một mẫu tin không đọc được để chẩn đoán
                self.last_bad[kind] = str({k: v for k, v in msg.items() if k != "_raw"})[:300]
            return
        rec.pop("late_seconds", None)
        rec["_at"] = self._clock()
        with self._lock:
            (self._trades if kind == "trade" else self._quotes)[rec["symbol"]] = rec
            self.last_msg_at = rec["_at"]
            self.n_msgs += 1
            self.n_by_kind[kind] = self.n_by_kind.get(kind, 0) + 1
        if kind == "quote" and self._cache is not None:
            sym = rec["symbol"]
            if rec["_at"] - self._cached_at.get(sym, 0) >= CACHE_EVERY_S:
                self._cached_at[sym] = rec["_at"]
                try:
                    self._cache.save(rec, rec["_at"])
                except Exception as exc:  # noqa: BLE001
                    log.warning("Không ghi được tệp đệm sổ lệnh: %s", exc)

    def flush_cache(self) -> None:
        """Ghi ngay sổ lệnh mới nhất của mọi mã (dùng khi đóng)."""
        if self._cache is None:
            return
        with self._lock:
            recs = [dict(r) for r in self._quotes.values()]
        for r in recs:
            if r.get("_at", 0) > self._cached_at.get(r["symbol"], 0):
                try:
                    self._cache.save(r, r["_at"])
                    self._cached_at[r["symbol"]] = r["_at"]
                except Exception:  # noqa: BLE001
                    pass

    def _get(self, store: dict, symbol: str, day: str | None) -> dict | None:
        with self._lock:
            rec = store.get(symbol.upper())
        if rec is None or (day is not None and rec.get("trading_date") != day):
            return None
        return dict(rec)

    def quote(self, symbol: str, day: str | None = None) -> dict | None:
        return self._get(self._quotes, symbol, day)

    def trade(self, symbol: str, day: str | None = None) -> dict | None:
        return self._get(self._trades, symbol, day)

    def quote_frame(self, symbol: str, day: str | None = None) -> pd.DataFrame:
        """Sổ lệnh mới nhất dạng một dòng, cùng cột với bảng quotes (để dùng chung code hiển thị và ăn sổ lệnh)."""
        rec = self.quote(symbol, day)
        if rec is None:
            return pd.DataFrame()
        rec.pop("_at", None)
        df = pd.DataFrame([rec])
        df["ts"] = pd.to_datetime(df["ts"])
        return df

    def is_fresh(self, rec: dict | None) -> bool:
        return rec is not None and self._clock() - rec.get("_at", 0) <= FRESH_S
