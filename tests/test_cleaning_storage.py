from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum

import pytest

from data.cleaning import (normalize_bar, normalize_daily, normalize_quote, normalize_trade, now_vn,
                           parse_any_ts, to_float)
from data.storage import Storage
from ssi_api.client import message_kind, sdk_date, to_plain

# ------------------------------------------------------------------ mô phỏng model SDK v3


class Side(Enum):
    BUY = "B"


@dataclass
class TradeMessage:
    trading_time: str = ""
    symbol: str = ""
    price: float = 0
    quantity: int = 0
    side: Side = Side.BUY
    total_volume: int = 0
    avg: float | None = None


@dataclass
class QuoteMessage:
    trading_time: str = ""
    symbol: str = ""
    bid_prices: list = field(default_factory=list)
    bid_volumes: list = field(default_factory=list)
    ask_prices: list = field(default_factory=list)
    ask_volumes: list = field(default_factory=list)


def test_to_plain_and_kind():
    m = TradeMessage("2026/11/16 09:15:00", "FPT", 120000, 100, Side.BUY, 5000, 119900.5)
    d = to_plain(m)
    assert d["side"] == "B" and d["avg"] == 119900.5
    assert message_kind(m) == "trade" and message_kind(QuoteMessage()) == "quote"
    assert message_kind(object()) == "other"
    assert sdk_date(date(2026, 11, 6)) == "2026/11/06"


# ------------------------------------------------------------------ thời gian
@pytest.mark.parametrize("raw", [
    "2026/11/16 13:00:05", "2026-11-16 13:00:05", "16/11/2026 13:00:05", "2026-11-16T13:00:05+07:00",
    "2026-11-16T06:00:05Z", "2026/11/16 13:00:05.072",
])
def test_parse_any_ts_formats(raw):
    ts = parse_any_ts(raw)
    assert ts is not None and ts.utcoffset().total_seconds() == 7 * 3600
    assert (ts.year, ts.month, ts.day, ts.hour, ts.minute, ts.second) == (2026, 11, 16, 13, 0, 5)


def test_parse_any_ts_epoch_and_time_only():
    epoch_ms = int(datetime(2026, 11, 16, 6, 0, 5).timestamp() * 1000)  # giờ máy chạy test
    assert parse_any_ts(epoch_ms) == parse_any_ts(epoch_ms / 1000)
    t = parse_any_ts("09:15:00", default_day=date(2026, 11, 16))
    assert t.isoformat() == "2026-11-16T09:15:00+07:00"
    assert parse_any_ts("10:00").date() == now_vn().date()


def test_parse_any_ts_rejects_garbage_and_future():
    assert parse_any_ts(None) is None and parse_any_ts("") is None and parse_any_ts("rác") is None
    assert parse_any_ts("2099/01/01 09:00:00") is None


def test_to_float_tolerant():
    assert to_float("1,234.5") == 1234.5
    assert to_float("ATO") is None and to_float(None) is None and to_float(True) is None


# ------------------------------------------------------------------ chuẩn hóa tin
def test_normalize_quote_levels_and_dedup_hash():
    m = to_plain(QuoteMessage("2026/11/16 09:30:00", "fpt", [119900, 119800, 119700], [1000, 2000, 3000],
                              [120000, 120100], [500, 700]))
    r1, r2 = normalize_quote(m), normalize_quote(dict(m))
    assert r1["symbol"] == "FPT" and r1["trading_date"] == "2026-11-16"
    assert (r1["bid_px3"], r1["bid_vol3"], r1["ask_px2"], r1["ask_px3"]) == (119700, 3000, 120100, None)
    assert r1["bid_px10"] is None
    assert r1["msg_hash"] == r2["msg_hash"]


def test_normalize_quote_invalid():
    assert normalize_quote(to_plain(QuoteMessage("2026/11/16 09:30:00", "FPT"))) is None  # sổ trống
    assert normalize_quote(to_plain(QuoteMessage("", "FPT", [1], [1]))) is None             # thiếu giờ


def test_normalize_trade_real_ssi_format():
    # mẫu tin thật từ SSI v3 (17/11/2026), có mili-giây
    r = normalize_trade({"type": "trade", "trading_time": "2026/11/17 09:38:35.072", "symbol": "MBB", "price": 18800,
                         "quantity": 200, "side": "S", "total_volume": 1480800, "avg": 18900})
    assert r is not None and r["ts"].startswith("2026-11-17T09:38:35.072") and r["last_vol"] == 200


def test_normalize_trade():
    r = normalize_trade(to_plain(TradeMessage("2026/11/16 10:00:01", "hpg", 27000, 100, Side.BUY, 9900, 27012.5)))
    assert r["symbol"] == "HPG" and r["last_price"] == 27000 and r["last_vol"] == 100
    assert r["total_vol"] == 9900 and r["avg_price"] == 27012.5 and r["side"] == "B"
    # giá dạng chữ (ATO/ATC) hoặc khối lượng 0 → bỏ
    assert normalize_trade({"trading_time": "2026/11/16 09:00:00", "symbol": "HPG", "price": "ATO", "quantity": 100}) is None
    assert normalize_trade({"trading_time": "2026/11/16 09:00:00", "symbol": "HPG", "price": 27000, "quantity": 0}) is None


def test_normalize_bar_and_daily():
    row = {"symbol": "FPT", "trading_date": "2026/11/13 09:15:00", "open_price": 1, "high_price": 2,
           "low_price": 0.5, "close_price": 1.5, "volume": 100, "value": 150}
    b = normalize_bar(row)
    assert b["ts"] == "2026-11-13T09:15:00+07:00" and b["close"] == 1.5
    d = normalize_daily({**row, "trading_date": "2026/11/13"})
    assert d["trading_date"] == "2026-11-13" and "ts" not in d
    assert normalize_bar({**row, "close_price": 0}) is None


# ------------------------------------------------------------------ lưu trữ
def test_storage_roundtrip_dedup_and_sample(tmp_path):
    st = Storage(tmp_path / "t.db")
    r = normalize_trade({"trading_time": "2026/11/16 09:30:00", "symbol": "FPT", "price": 120000, "quantity": 100})
    assert st.insert_trades([r, dict(r)]) == 1   # bản sao bị bỏ qua
    assert st.insert_trades([r]) == 0
    df = st.load_trades("FPT")
    assert len(df) == 1 and str(df["ts"].dt.tz) == "Asia/Ho_Chi_Minh"
    assert st.symbols() == ["FPT"] and st.trading_dates("FPT") == ["2026-11-16"]
    st.log_event("test", "ok")
    assert st.status()["trades"]["rows"] == 1
    files = st.export_sample(tmp_path / "sample", "FPT")
    assert [f.name for f in files] == ["trades_FPT.csv"]


def test_storage_bars_upsert(tmp_path):
    st = Storage(tmp_path / "t.db")
    b = {"symbol": "FPT", "ts": "2026-11-16T09:00:00+07:00", "trading_date": "2026-11-16",
         "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 100, "value": 150}
    st.upsert_bars([b])
    st.upsert_bars([{**b, "close": 1.7}])
    df = st.load_bars("FPT")
    assert len(df) == 1 and df["close"].iloc[0] == 1.7
    assert st.bar_days() == {"FPT": 1}
