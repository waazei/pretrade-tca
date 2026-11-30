"""Chế độ realtime: dữ liệu phiên đang xét + lịch sử trước phiên đó; lịch nhiều phiên từ thời điểm bất kỳ."""
from datetime import datetime

import numpy as np
import pandas as pd
import pytest

from analytics.live import build_snapshot, expected_share_by, session_position
from analytics.spread_model import SpreadCalibration
from finance.schedule import build_horizon, horizon_schedule, sessions_needed
from finance.volume_profile import intraday_volume_profile, session_bins

from conftest import TZ, _session_minutes


def _bars(days, vol_scale=1.0, noise=100, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for d in days:
        for hh, mm in _session_minutes():
            ts = datetime(2026, 11, d, hh, mm, tzinfo=TZ)
            px = 100_000 + rng.integers(-3, 4) * noise
            rows.append({"symbol": "TST", "ts": ts, "trading_date": ts.strftime("%Y-%m-%d"),
                         "open": px, "high": px + noise, "low": px - noise, "close": px + noise * rng.choice([-1, 1]),
                         "volume": 1000.0 * vol_scale, "value": None})
    return pd.DataFrame(rows)


def _daily(days):
    return pd.DataFrame([{"symbol": "TST", "trading_date": f"2026-11-{d:02d}", "open": 100_000, "high": 101_000,
                          "low": 99_000, "close": 100_000 + (d % 3) * 500, "volume": 255_000.0,
                          "value": 255_000.0 * 1e5} for d in days])


HIST = [2, 3, 4, 5, 6, 9, 10, 11]
CAL = SpreadCalibration(None, {"tất cả": 0.0}, 0)


def test_session_position_phases():
    at = lambda h, m: pd.Timestamp(datetime(2026, 11, 12, h, m, tzinfo=TZ))
    assert session_position(at(8, 30))[:2] == ("pre", "09:00")
    phase, b, frac = session_position(at(14, 3))
    assert (phase, b) == ("open", "14:00") and frac == pytest.approx(12 / 15)
    assert session_position(at(12, 0))[:2] == ("lunch", "13:00")
    assert session_position(at(15, 0))[0] == "closed"


def test_expected_share_is_monotone_and_complete():
    prof = intraday_volume_profile(_bars(HIST))
    t = [pd.Timestamp(datetime(2026, 11, 12, h, m, tzinfo=TZ)) for h, m in ((9, 0), (10, 7), (12, 0), (14, 3), (15, 0))]
    s = [expected_share_by(prof, x) for x in t]
    assert s[0] == 0 and s[-1] == 1 and all(a <= b for a, b in zip(s, s[1:]))


def test_snapshot_uses_only_earlier_sessions_and_detects_busy_day():
    hist = _bars(HIST)
    today = _bars([12], vol_scale=2.0, seed=1)
    as_of = pd.Timestamp(datetime(2026, 11, 12, 14, 3, tzinfo=TZ))
    snap = build_snapshot("TST", "HOSE", as_of, today, pd.concat([hist, today]), _daily(HIST + [12]),
                          pd.DataFrame(columns=["trading_date", "source", "spread_bps", "n_obs", "tick_bps"]),
                          CAL, "db")
    assert snap.session_date == "2026-11-12"
    assert snap.last_bar < as_of.isoformat()                       # không dùng nến sau thời điểm phân tích
    assert snap.adv == pytest.approx(255_000.0)                    # ADV chỉ từ phiên trước
    assert snap.volume_ratio_raw == pytest.approx(2.0, rel=0.05)   # hôm nay gấp đôi bình thường
    assert snap.volume_ratio == pytest.approx(2.0, rel=0.05)       # đã qua >30% phiên → không co
    assert (snap.phase, snap.start_bin) == ("open", "14:00")
    assert snap.adv_live == pytest.approx(snap.adv * snap.volume_ratio)


def test_early_session_ratios_shrink_towards_one():
    hist = _bars(HIST)
    today = _bars([12], vol_scale=3.0, noise=400, seed=2)
    as_of = pd.Timestamp(datetime(2026, 11, 12, 9, 20, tzinfo=TZ))
    snap = build_snapshot("TST", "HOSE", as_of, today, hist, _daily(HIST),
                          pd.DataFrame(columns=["trading_date", "source", "spread_bps", "n_obs", "tick_bps"]),
                          CAL, "db")
    assert 1.0 <= snap.volume_ratio < snap.volume_ratio_raw         # ít dữ liệu → tin ít
    assert snap.sigma_ratio == 1.0                                  # <30 lợi suất → chưa điều chỉnh


def test_after_close_starts_next_session():
    hist = _bars(HIST)
    today = _bars([12])
    as_of = pd.Timestamp(datetime(2026, 11, 14, 10, 0, tzinfo=TZ))  # thứ Bảy, phiên gần nhất 12/11
    snap = build_snapshot("TST", "HOSE", as_of, today, hist, _daily(HIST), pd.DataFrame(
        columns=["trading_date", "source", "spread_bps", "n_obs", "tick_bps"]), CAL, "ssi")
    assert snap.next_session and snap.start_bin == "09:00" and snap.expected_share == 1.0


def _flat_profile(v=10_000.0):
    b = session_bins()
    return pd.DataFrame({"bin": b, "share": [1 / len(b)] * len(b), "mean_volume": [v] * len(b)})


def test_horizon_spans_sessions_and_scales_today():
    h = build_horizon(_flat_profile(), "14:00", "10:00", n_sessions=3, first_bin_fraction=0.5, today_scale=2.0)
    assert list(h["session"].unique()) == [0, 1, 2]
    assert h.loc[h["key"] == "P0 14:00", "expected_volume"].item() == 10_000.0     # 10k × 2 × 0,5
    assert h.loc[h["key"] == "P0 14:15", "expected_volume"].item() == 20_000.0
    assert h[h["session"] == 1]["bin"].tolist() == session_bins()                 # phiên giữa: cả ngày
    assert h[h["session"] == 2]["bin"].max() < "10:00"                            # phiên cuối: tới giờ kết thúc


def test_horizon_schedule_lots_and_pov_cap():
    h = build_horizon(_flat_profile(), "14:00", n_sessions=2)
    s = horizon_schedule(12_300, h, participation=0.2)
    assert s["vwap_qty"].sum() == 12_300 and (s["vwap_qty"] % 100 == 0).all()
    assert (s["pov_qty"] <= 0.2 * s["expected_volume"] + 1e-9).all()
    assert s["pov_remaining"].iloc[-1] == 0


def test_sessions_needed_grows_with_order_size():
    p = _flat_profile()          # 17 khung × 10k = 170k cp/phiên; trần 20% → 34k cp/phiên
    assert sessions_needed(20_000, p, "09:00", 0.2) == 1
    assert sessions_needed(60_000, p, "09:00", 0.2) == 2
    assert sessions_needed(10**9, p, "09:00", 0.2, max_sessions=5) == 5
    assert sessions_needed(20_000, p, "14:00", 0.2) == 2                         # 14:00 chỉ còn 3 khung


def test_before_first_bar_today_analyses_today_not_next_session():
    hist = _bars(HIST)
    last = _bars([11])                                               # REST trả phiên gần nhất (11/11) vì hôm nay chưa có nến
    as_of = pd.Timestamp(datetime(2026, 11, 12, 9, 5, tzinfo=TZ))    # 9:05, đang khớp định kỳ ATO
    snap = build_snapshot("TST", "HOSE", as_of, last, hist, _daily(HIST),
                          pd.DataFrame(columns=["trading_date", "source", "spread_bps", "n_obs", "tick_bps"]),
                          CAL, "ssi", prev_close=12345.0)
    assert snap.session_date == "2026-11-12" and not snap.next_session
    assert (snap.phase, snap.start_bin, snap.n_bars) == ("open", "09:00", 0)
    assert snap.ref_price == pytest.approx(float(last["close"].iloc[-1]))   # tham chiếu = đóng cửa 11/11
    assert snap.volume_ratio == 1.0 and snap.sigma_ratio == 1.0

    late = pd.Timestamp(datetime(2026, 11, 12, 10, 30, tzinfo=TZ))   # 10:30 vẫn không có nến → ngày nghỉ
    assert build_snapshot("TST", "HOSE", late, last, hist, _daily(HIST), pd.DataFrame(
        columns=["trading_date", "source", "spread_bps", "n_obs", "tick_bps"]), CAL, "ssi").next_session
