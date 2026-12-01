"""Kéo dữ liệu lịch sử qua REST (SSI v3): nến 1 phút và nến ngày → SQLite (upsert, không trùng).

Dùng để ước lượng hồ sơ khối lượng trong ngày, ADV, σ ngày, Amihud, Kyle λ.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from ssi_api.client import fetch_daily_vwap, fetch_ohlc, is_auth_error, keep_fresh

from .cleaning import normalize_bar, normalize_daily, normalize_vwap
from .storage import Storage

log = logging.getLogger(__name__)


def _fresh(auth, token_path, force: bool = False) -> None:
    try:
        keep_fresh(auth, token_path, margin_s=10**9 if force else 600)
    except Exception as exc:  # noqa: BLE001 — refresh token hết hạn → để lỗi hiện ra ở lần gọi sau
        log.warning("Không gia hạn được phiên: %s", exc)


def fetch_history(auth, storage: Storage, symbols: list[str],
                  intraday_days: int = 30, daily_days: int = 120, token_path=None) -> dict:
    today = date.today()
    summary: dict[str, dict] = {}
    for sym in symbols:
        _fresh(auth, token_path)
        for attempt in (1, 2):
            s = _fetch_one(auth, storage, sym, today, intraday_days, daily_days)
            if attempt == 1 and s["error"] and is_auth_error(Exception(s["error"])):
                log.warning("%s: token hết hạn giữa chừng — gia hạn rồi thử lại.", sym)
                _fresh(auth, token_path, force=True)
                continue
            break
        if s["error"]:
            log.error("%s: lỗi kéo lịch sử: %s", sym, s["error"])
            storage.log_event("history_error", f"{sym}: {s['error']}")
        else:
            log.info("%s: %d nến 1 phút (từ %s), %d nến ngày", sym, s["bars"], s["first_bar"], s["daily"])
        if s["dropped"]:
            log.warning("%s: loại %d nến bất thường khi chuẩn hóa", sym, s["dropped"])
            storage.log_event("bars_dropped", f"{sym}: {s['dropped']}")
        if s["vwap_error"]:
            log.warning("%s: không lấy được VWAP chính thức: %s", sym, s["vwap_error"])
            storage.log_event("vwap_error", f"{sym}: {s['vwap_error']}")
        summary[sym] = s
    storage.log_event("history_fetched", str({k: (v["bars"], v["daily"]) for k, v in summary.items()}))
    return summary


def _fetch_one(auth, storage: Storage, sym: str, today: date, intraday_days: int, daily_days: int) -> dict:
    """Kéo 1 mã. Không ghi log lỗi ở đây — fetch_history quyết định thử lại hay báo lỗi."""
    s: dict = {"bars": 0, "daily": 0, "vwap": 0, "first_bar": None, "error": None, "vwap_error": None,
               "dropped": 0}
    try:
        # Nến 1 phút theo từng khúc 7 ngày để mỗi lần gọi gọn và dễ xác định lỗi
        start = today - timedelta(days=intraday_days)
        while start <= today:
            end = min(start + timedelta(days=6), today)
            raw_bars = fetch_ohlc(auth, sym, "1m", start, end)
            bars = [b for b in (normalize_bar(r) for r in raw_bars) if b]
            s["dropped"] += len(raw_bars) - len(bars)   # nến bất thường (giá ≤ 0, High < Low, …) bị loại
            storage.upsert_bars(bars)
            s["bars"] += len(bars)
            if bars and s["first_bar"] is None:
                s["first_bar"] = bars[0]["trading_date"]
            start = end + timedelta(days=1)

        rows = fetch_ohlc(auth, sym, "1d", today - timedelta(days=daily_days), today)
        dailies = [d for d in (normalize_daily(r) for r in rows) if d]
        s["dropped"] += len(rows) - len(dailies)
        storage.upsert_daily(dailies)
        s["daily"] = len(dailies)
    except Exception as exc:  # noqa: BLE001
        s["error"] = str(exc)
        if is_auth_error(exc):
            return s                       # token hết hạn → để fetch_history gia hạn và thử lại cả mã
    try:  # VWAP chính thức — tách riêng để lỗi ở đây không làm mất nến đã kéo
        raw = fetch_daily_vwap(auth, sym, today - timedelta(days=intraday_days), today)
        s["vwap"] = storage.set_daily_vwap([v for v in (normalize_vwap(r) for r in raw) if v])
    except Exception as exc:  # noqa: BLE001
        s["vwap_error"] = str(exc)
    return s
