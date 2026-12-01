"""F08 — dữ liệu bất thường không được lọt qua lớp chuẩn hóa."""
import pytest

from data.cleaning import normalize_bar, normalize_trade, normalize_vwap, parse_any_ts, to_float

ROW = {"symbol": "FPT", "trading_date": "2026/11/13 09:15:00", "open_price": 100, "high_price": 102,
       "low_price": 99, "close_price": 101, "volume": 1000, "value": 101000}


@pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", float("nan"), float("inf")])
def test_non_finite_numbers_are_missing(raw):
    assert to_float(raw) is None


@pytest.mark.parametrize("raw", [10**30, "99999999999999999999", 1e300])
def test_huge_epoch_rejected_not_crash(raw):
    assert parse_any_ts(raw) is None


def test_future_epoch_rejected():
    assert parse_any_ts(4102444800) is None          # 01/01/2100


def test_utc_string_converted_to_vn_time():
    assert parse_any_ts("2026-11-13T02:15:00+00:00").isoformat() == "2026-11-13T09:15:00+07:00"


def test_valid_bar_kept():
    b = normalize_bar(ROW)
    assert (b["open"], b["high"], b["low"], b["close"], b["volume"]) == (100, 102, 99, 101, 1000)


@pytest.mark.parametrize("patch", [
    {"close_price": -1}, {"close_price": "nan"}, {"open_price": -5},
    {"high_price": 98},                       # High < Low
    {"high_price": 100.5},                    # High < Close
    {"low_price": 101.5},                     # Low > Open
    {"volume": -10}, {"value": -1},
    {"trading_date": "2099/01/01 09:15:00"},  # tương lai
])
def test_abnormal_bar_dropped(patch):
    assert normalize_bar({**ROW, **patch}) is None


def test_missing_ohlc_fields_not_turned_into_zero():
    b = normalize_bar({**ROW, "open_price": 0, "high_price": None, "low_price": ""})
    assert b is not None and b["open"] is None and b["high"] is None and b["low"] is None
    assert normalize_bar({**ROW, "volume": None})["volume"] is None


@pytest.mark.parametrize("price,qty", [(-27000, 100), (27000, -100), ("inf", 100), (27000, "nan")])
def test_abnormal_trade_dropped(price, qty):
    assert normalize_trade({"trading_time": "2026/11/16 10:00:00", "symbol": "HPG",
                            "price": price, "quantity": qty}) is None


def test_abnormal_vwap_dropped():
    assert normalize_vwap({"symbol": "FPT", "trading_date": "2026/11/13", "vwap": -1}) is None
    assert normalize_vwap({"symbol": "FPT", "trading_date": "2026/11/13", "vwap": "nan"}) is None
