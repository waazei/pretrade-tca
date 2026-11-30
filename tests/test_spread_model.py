import json
import time
import sys
import types
from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from analytics.spread_model import (MIN_QUOTES_PER_DAY, SpreadCalibration, accuracy_table, choose_spread,
                                    fit_calibration, out_of_sample_spread, paired_observations,
                                    quote_spread_by_day)
from data.cleaning import TZ, normalize_vwap
from data.storage import Storage
from finance.spread_estimators import (abdi_ranaldo_bps, continuous_mask, corwin_schultz_bps,
                                       daily_spread_estimates, tick_size, tick_spread_bps)


# ------------------------------------------------------------------ dữ liệu giả lập có spread biết trước
def bounce_bars(spread_bps: float, day: str = "2026-11-16", seed: int = 0, sigma_min: float = 4e-4) -> pd.DataFrame:
    """Giá hiệu quả đi ngẫu nhiên; mỗi phút 12 lần khớp ngẫu nhiên ở giá mua hoặc giá bán (± nửa spread)."""
    rng = np.random.default_rng(seed)
    start = datetime.fromisoformat(day).replace(hour=9, minute=15, tzinfo=TZ)
    minutes = [start + timedelta(minutes=i) for i in range(135)]
    minutes += [start.replace(hour=13, minute=0) + timedelta(minutes=i) for i in range(90)]
    logm, half, rows = np.log(50_000.0), spread_bps / 2e4, []
    for ts in minutes:
        prices = []
        for _ in range(12):
            logm += rng.normal(0, sigma_min / np.sqrt(12))
            prices.append(np.exp(logm + half * rng.choice([-1, 1])))
        rows.append({"symbol": "TST", "ts": ts, "trading_date": day, "open": prices[0], "high": max(prices),
                     "low": min(prices), "close": prices[-1], "volume": 1000.0, "value": 5e7})
    return pd.DataFrame(rows)


def test_tick_size_rules():
    assert (tick_size(9_990), tick_size(10_000), tick_size(49_950), tick_size(50_000)) == (10, 50, 50, 100)
    assert tick_size(21_300, "HNX") == 100 and tick_size(5_000, "UPCOM") == 100
    assert tick_spread_bps(21_300) == pytest.approx(50 / 21_300 * 1e4)
    assert np.isnan(tick_spread_bps(0))


@pytest.mark.parametrize("true_bps", [20.0, 60.0])
def test_abdi_ranaldo_recovers_known_spread(true_bps):
    est = np.mean([abdi_ranaldo_bps(bounce_bars(true_bps, seed=s)) for s in range(5)])
    assert est == pytest.approx(true_bps, rel=0.30)


def test_corwin_schultz_nonnegative_and_ordered():
    lo = corwin_schultz_bps(bounce_bars(10.0))
    hi = corwin_schultz_bps(bounce_bars(80.0))
    assert 0 <= lo < hi


def test_estimators_need_enough_bars():
    assert np.isnan(abdi_ranaldo_bps(bounce_bars(20.0).head(10)))


def test_continuous_mask_excludes_auctions_and_lunch():
    ts = pd.Series(pd.to_datetime(["2026-11-16 09:05:00+07:00", "2026-11-16 09:15:00+07:00",
                                   "2026-11-16 12:00:00+07:00", "2026-11-16 14:35:00+07:00"]))
    assert continuous_mask(ts).tolist() == [False, True, False, False]


def test_continuous_mask_hnx_starts_at_0900():
    """HNX không có ATO: 09:00–09:14 là khớp lệnh liên tục; ATC/PLO và nghỉ trưa vẫn bị loại."""
    ts = pd.Series(pd.to_datetime(["2026-11-16 09:00:00+07:00", "2026-11-16 09:14:59+07:00",
                                   "2026-11-16 11:29:00+07:00", "2026-11-16 12:00:00+07:00",
                                   "2026-11-16 14:35:00+07:00", "2026-11-16 14:50:00+07:00"]))
    assert continuous_mask(ts, "HNX").tolist() == [True, True, True, False, False, False]
    assert continuous_mask(ts, "HOSE").tolist() == [False, False, True, False, False, False]
    assert continuous_mask(ts, "UPCOM").tolist()[0] is True


def test_hnx_early_quotes_counted_in_spread():
    """Quote HNX lúc 09:00–09:14 vào spread thật của ngày; với HOSE thì bị loại (đang ATO)."""
    early = quotes_day("2026-11-16", 400, n=60)                       # spread 40 bps
    early["ts"] = early["ts"] - pd.Timedelta(minutes=20)               # 09:00:00 … 09:09:50
    late = quotes_day("2026-11-16", 100, n=MIN_QUOTES_PER_DAY + 10)    # spread 10 bps từ 09:20
    q = pd.concat([early, late])
    hose = quote_spread_by_day(q, "HOSE").iloc[0]
    hnx = quote_spread_by_day(q, "HNX").iloc[0]
    assert hose["spread_bps"] == pytest.approx(10.0) and hose["n_obs"] == MIN_QUOTES_PER_DAY + 10
    assert hnx["spread_bps"] > 10.0 and hnx["n_obs"] == MIN_QUOTES_PER_DAY + 70


def test_daily_estimates_have_tick_floor():
    est = daily_spread_estimates(bounce_bars(1.0), "HOSE")   # spread thật < 1 bước giá
    row = est.iloc[0]
    assert row["tick_bps"] == pytest.approx(tick_size(row["price"]) / row["price"] * 1e4)
    assert row["est_bps"] >= row["tick_bps"] > row["ar_bps"]       # ước lượng không thấp hơn 1 bước giá
    assert daily_spread_estimates(pd.DataFrame(), "HOSE").empty


# ------------------------------------------------------------------ spread thật từ sổ lệnh
def quotes_day(day: str, spread: float, n: int = MIN_QUOTES_PER_DAY + 10) -> pd.DataFrame:
    start = datetime.fromisoformat(day).replace(hour=9, minute=20, tzinfo=TZ)
    return pd.DataFrame({"ts": [start + timedelta(seconds=10 * i) for i in range(n)], "trading_date": day,
                         "bid_px1": 100_000 - spread / 2, "ask_px1": 100_000 + spread / 2})


def test_quote_spread_by_day():
    q = pd.concat([quotes_day("2026-11-16", 100), quotes_day("2026-11-17", 200)])
    r = quote_spread_by_day(q).set_index("trading_date")
    assert r.loc["2026-11-16", "spread_bps"] == pytest.approx(10.0)
    assert r.loc["2026-11-17", "spread_bps"] == pytest.approx(20.0)
    assert r.loc["2026-11-16", "n_obs"] == MIN_QUOTES_PER_DAY + 10


# ------------------------------------------------------------------ chọn spread, kiểm chứng, hiệu chỉnh
def _seed(st: Storage):
    rows = []
    for sym, real, est in (("AAA", 10, 8), ("BBB", 20, 16), ("CCC", 40, 32)):
        for d in ("2026-11-16", "2026-11-17"):
            rows.append({"symbol": sym, "trading_date": d, "source": "quote", "spread_bps": real, "n_obs": 1000})
            rows.append({"symbol": sym, "trading_date": d, "source": "est", "spread_bps": est, "n_obs": 200,
                         "tick_bps": est * 0.9, "ar_bps": est, "cs_bps": est * 1.5})
    rows.append({"symbol": "DDD", "trading_date": "2026-11-17", "source": "est", "spread_bps": 30, "n_obs": 200})
    rows.append({"symbol": "EEE", "trading_date": "2026-11-17", "source": "quote", "spread_bps": 99, "n_obs": 5})
    rows.append({"symbol": "EEE", "trading_date": "2026-11-17", "source": "est", "spread_bps": 50, "n_obs": 200})
    st.upsert_spread_daily(rows)


def test_choose_spread_prefers_real_then_calibrated_estimate(tmp_path):
    st = Storage(tmp_path / "t.db")
    _seed(st)
    cal = fit_calibration(st, ["AAA", "BBB", "CCC", "DDD", "EEE"], min_pairs=99)
    assert cal.offsets["tất cả"] == pytest.approx(4.0)       # thật − ước lượng = 2, 4, 8 (x2 ngày) → median 4
    a = choose_spread(st, "AAA", cal, np.nan)
    assert (a.source, a.spread_bps, a.n_days) == ("quote", 10.0, 2)
    d = choose_spread(st, "DDD", cal, np.nan)
    assert d.source == "est" and d.spread_bps == pytest.approx(30 + 4.0)
    e = choose_spread(st, "EEE", cal, np.nan)                 # quote quá ít → không coi là spread thật
    assert e.source == "est" and e.spread_bps == pytest.approx(50 + 4.0)
    assert choose_spread(st, "ZZZ", cal, np.nan).source == "none"


def test_calibrated_spread_never_below_one_tick():
    cal = SpreadCalibration(None, {"tất cả": -5.0}, 10)
    assert cal.apply(12.0, np.nan, tick_bps=10.0) == pytest.approx(10.0)   # 12 − 5 = 7 < 1 bước giá → 10
    assert cal.apply(20.0, np.nan, tick_bps=10.0) == pytest.approx(15.0)
    assert np.isnan(cal.apply(float("nan"), np.nan))


def test_out_of_sample_uses_only_past_days():
    """Ngày test có sai lệch khác hẳn các ngày train → bù fit từ quá khứ không 'biết' ngày test."""
    rows = []
    for i, d in enumerate(["2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]):
        gap = 2.0 if i < 3 else 10.0                          # 3 ngày đầu thật = ước lượng + 2; ngày cuối + 10
        for s in ("AAA", "BBB", "CCC", "DDD", "EEE", "FFF"):
            rows.append({"symbol": s, "trading_date": d, "real_bps": 20 + gap, "est_bps": 20.0, "tick_bps": 20.0})
    pairs = pd.DataFrame(rows)
    liq = pd.Series({s: v for s, v in zip("AAA BBB CCC DDD EEE FFF".split(), [1, 2, 3, 4, 5, 6])}, dtype=float)
    oos = out_of_sample_spread(pairs, liq, min_train_days=3, min_pairs=1).set_index(["cách", "nhóm"])
    assert oos.loc[("Ước lượng thô", "tất cả"), "MAE bps"] == pytest.approx(10.0)
    assert oos.loc[("Thô + bù cộng theo nhóm (app dùng)", "tất cả"), "MAE bps"] == pytest.approx(8.0)  # bù +2
    assert oos.loc[("Thô + bù cộng theo nhóm (app dùng)", "tất cả"), "n"] == 6   # chỉ ngày thứ 4 là test


def test_additive_beats_ratio_when_error_is_additive():
    """Khi spread thật = ước lượng + hằng số (trường hợp 1 bước giá + phần vượt), hệ số nhân fit trên mã
    giá thấp (bps lớn) sẽ thổi phồng sai số ở mã khác; bù cộng thì không."""
    rows = []
    for d in ["2026-11-03", "2026-11-04", "2026-11-05", "2026-11-06"]:
        for s, est in (("AAA", 10.0), ("BBB", 10.0), ("CCC", 100.0)):
            rows.append({"symbol": s, "trading_date": d, "real_bps": est + 3.0, "est_bps": est, "tick_bps": est})
    pairs = pd.DataFrame(rows)
    liq = pd.Series({"AAA": 1.0, "BBB": 1.0, "CCC": 1.0}, dtype=float)
    oos = out_of_sample_spread(pairs, liq, min_train_days=3, min_pairs=1).set_index(["cách", "nhóm"])
    add = oos.loc[("Thô + bù cộng theo nhóm (app dùng)", "tất cả"), "MAE bps"]
    mul = oos.loc[("Thô × hệ số nhân theo nhóm (cách cũ)", "tất cả"), "MAE bps"]
    assert add == pytest.approx(0.0) and mul > 5


def test_paired_observations_and_accuracy(tmp_path):
    st = Storage(tmp_path / "t.db")
    _seed(st)
    pairs = paired_observations(st)
    assert len(pairs) == 6 and "EEE" not in set(pairs["symbol"])
    acc = accuracy_table(pairs).set_index("cách ước lượng")
    row = acc.loc["Ước lượng thô = max(bước giá, A–R)"]
    assert row["lệch TB bps"] < 0 and row["tương quan thứ hạng (Spearman, theo mã)"] == pytest.approx(1.0)


def test_calibration_json_roundtrip(tmp_path):
    cal = SpreadCalibration((1e9, 5e9), {"tất cả": 2.0, "thấp": 6.0}, 12)
    p = tmp_path / "c.json"
    p.write_text(cal.to_json(), encoding="utf-8")
    back = SpreadCalibration.load(p)
    assert back.tier(2e8) == "thấp" and back.offset(2e8) == 6.0 and back.offset(3e9) == 2.0
    assert back.apply(20.0, 2e8) == pytest.approx(26.0)
    assert SpreadCalibration.load(tmp_path / "khong_co.json").apply(20.0, 1) == pytest.approx(20.0)


def test_legacy_ratio_calibration_file_still_loads(tmp_path):
    p = tmp_path / "old.json"
    p.write_text(json.dumps({"thresholds": [1e9, 5e9], "factors": {"tất cả": 1.2, "thấp": 1.5}, "n_pairs": 3}),
                 encoding="utf-8")
    old = SpreadCalibration.load(p)
    assert old.apply(20.0, 2e8) == pytest.approx(30.0) and old.describe(2e8) == "×1.50"


# ------------------------------------------------------------------ VWAP chính thức
def test_upsert_daily_keeps_vwap(tmp_path):
    st = Storage(tmp_path / "t.db")
    base = {"symbol": "FPT", "trading_date": "2026-11-16", "open": 1, "high": 2, "low": 1, "close": 2,
            "volume": 10, "value": 15}
    st.upsert_daily([base])
    st.set_daily_vwap([normalize_vwap({"symbol": "fpt", "trading_date": "2026/11/16", "vwap": 1.5})])
    st.upsert_daily([{**base, "close": 3}])                   # kéo lại OHLC không được xóa vwap
    d = st.load_daily("FPT")
    assert d["close"].iloc[0] == 3 and d["vwap"].iloc[0] == 1.5
    assert normalize_vwap({"symbol": "FPT", "trading_date": "2026/11/16", "vwap": 0}) is None


# ------------------------------------------------------------------ lưu & dùng lại token
@dataclass
class FakeToken:
    access_token: str
    token_type: str = "Bearer"
    expires_at: int = 0
    refresh_token: str = ""
    refresh_token_expires_at: int = 0


class FakeAuth:
    def __init__(self, expired=False, can_refresh=True):
        self.token, self.is_token_expired, self.can_refresh, self.refreshed = None, expired, can_refresh, False

    def set_token(self, t):
        self.token = t

    def refresh(self):
        self.refreshed = True
        self.token = FakeToken("new", expires_at=2_000_000_000, refresh_token="r2")


@pytest.fixture
def fake_sdk_token(monkeypatch):
    mod = types.ModuleType("ssi_sdk.models.auth")
    mod.Token = FakeToken
    for name in ("ssi_sdk", "ssi_sdk.models"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "ssi_sdk.models.auth", mod)


def test_token_save_restore_refresh(tmp_path, fake_sdk_token):
    from ssi_api.client import _restore_token, _save_token
    path = tmp_path / "token.json"
    _save_token(path, FakeToken("old", expires_at=int(time.time()) + 3000, refresh_token="r1"), with_otp=True)
    assert json.loads(path.read_text())["otp"] is True

    a = FakeAuth(expired=False)
    assert _restore_token(a, path, need_otp=True) and a.token.access_token == "old" and not a.refreshed
    b = FakeAuth(expired=True)
    assert _restore_token(b, path, need_otp=True) and b.refreshed
    assert json.loads(path.read_text())["token"]["access_token"] == "new"      # token mới được lưu lại
    assert not _restore_token(FakeAuth(expired=True, can_refresh=False), path, need_otp=True)


def test_token_without_otp_not_used_for_streaming(tmp_path, fake_sdk_token):
    from ssi_api.client import _restore_token, _save_token
    path = tmp_path / "token.json"
    _save_token(path, FakeToken("x"), with_otp=False)
    assert not _restore_token(FakeAuth(), path, need_otp=True)
    assert _restore_token(FakeAuth(), path, need_otp=False)
    assert not _restore_token(FakeAuth(), tmp_path / "none.json", need_otp=False)


def test_refresh_if_stale_skips_when_current(tmp_path):
    """Giao diện không tính lại spread khi bảng spread_daily đã có ngày mới nhất."""
    from analytics.spread_model import refresh_spread_daily_if_stale, update_spread_daily
    st = Storage(tmp_path / "t.db")
    _seed(st)                                                    # spread_daily có tới 17/11
    assert refresh_spread_daily_if_stale(st, ["AAA"], {}) == 0   # chưa có sổ lệnh mới hơn → bỏ qua
    st.insert_quotes([{"symbol": "AAA", "ts": "2026-11-18T10:00:00+07:00", "trading_date": "2026-11-18",
                       "bid_px1": 10000, "ask_px1": 10050, "msg_hash": "q1", "received_at": "x"}])
    assert refresh_spread_daily_if_stale(st, ["AAA"], {}) > 0    # có phiên 18/11 chưa tính → tính bù
    assert refresh_spread_daily_if_stale(st, ["AAA"], {}) == 0   # đã mới → bỏ qua
