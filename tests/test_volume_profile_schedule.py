import pandas as pd
import pytest

from finance.schedule import pov_schedule, recommend_horizon, required_participation, vwap_schedule
from finance.volume_profile import assign_bin, intraday_volume_profile, profile_window, session_bins, u_shape_score


def test_session_bins_count():
    bins = session_bins(15)
    # sáng 09:00–11:30 = 10 bin, chiều 13:00–14:45 = 7 bin
    assert len(bins) == 17
    assert bins[0] == "09:00" and bins[-1] == "14:30"
    assert "11:30" not in bins and "12:00" not in bins


def test_assign_bin_session_end_prints_join_last_bin():
    ts = pd.to_datetime(["2026-11-16 14:45:00+07:00", "2026-11-16 11:30:00+07:00",
                         "2026-11-16 14:46:00+07:00", "2026-11-16 15:00:00+07:00"])
    out = assign_bin(pd.Series(ts))
    assert out.iloc[0] == "14:30" and out.iloc[1] == "11:15"   # khớp ATC / chốt phiên sáng
    assert pd.isna(out.iloc[2]) and pd.isna(out.iloc[3])       # sau ATC (thỏa thuận) → loại


def test_profile_keeps_atc_volume(bars_3days):
    b = bars_3days.copy()
    atc = b[b["ts"].dt.strftime("%H:%M") == "14:44"].copy()
    atc["ts"] = atc["ts"] + pd.Timedelta(minutes=1)            # thêm nến 14:45 rất lớn
    atc["volume"] = 1e7
    p = intraday_volume_profile(pd.concat([b, atc]))
    assert p.loc[p["bin"] == "14:30", "share"].iloc[0] > 0.5


def test_assign_bin_outside_session_is_nan():
    ts = pd.to_datetime(["2026-11-10 09:07:00+07:00", "2026-11-10 12:10:00+07:00", "2026-11-10 14:44:59+07:00"])
    out = assign_bin(pd.Series(ts))
    assert out.iloc[0] == "09:00" and pd.isna(out.iloc[1]) and out.iloc[2] == "14:30"


def test_profile_sums_to_one_and_u_shape(bars_3days):
    p = intraday_volume_profile(bars_3days)
    assert len(p) == 17
    assert p["share"].sum() == pytest.approx(1.0)
    assert (p["n_days"] == 3).all()
    assert u_shape_score(p) > 1.5  # đầu/cuối phiên nặng hơn trung bình


def test_profile_requires_min_days(bars_3days):
    one_day = bars_3days[bars_3days["trading_date"] == bars_3days["trading_date"].iloc[0]]
    assert intraday_volume_profile(one_day, min_days=3).empty


def test_profile_empty_input():
    assert intraday_volume_profile(pd.DataFrame()).empty


def test_profile_window_renormalizes(bars_3days):
    p = intraday_volume_profile(bars_3days)
    w = profile_window(p, "09:15", "11:30")
    assert len(w) == 9 and w["share"].sum() == pytest.approx(1.0)


def test_vwap_schedule_conserves_qty_and_lots(bars_3days):
    p = intraday_volume_profile(bars_3days)
    s = vwap_schedule(123_400, p, "09:00", "15:00")
    assert s["qty"].sum() == pytest.approx(123_400)
    assert (s["qty"][:-1] % 100 == 0).all()  # mọi lệnh con (trừ bin cuối) tròn lô


def test_vwap_schedule_invalid_qty(bars_3days):
    with pytest.raises(ValueError):
        vwap_schedule(0, intraday_volume_profile(bars_3days), "09:00", "15:00")


def test_pov_schedule_caps_and_remaining(bars_3days):
    p = intraday_volume_profile(bars_3days)
    tot = p["mean_volume"].sum()
    s = pov_schedule(tot, p, 0.10, "09:00", "15:00")  # muốn mua = 100% KL ngày với trần 10% → dư ~90%
    assert s["qty"].sum() <= 0.10 * tot + 100 * len(s)
    assert s["remaining"].iloc[-1] > 0.85 * tot
    with pytest.raises(ValueError):
        pov_schedule(100, p, 1.5, "09:00", "15:00")


def test_required_participation(bars_3days):
    p = intraday_volume_profile(bars_3days)
    tot = p["mean_volume"].sum()
    assert required_participation(0.2 * tot, p, "09:00", "15:00") == pytest.approx(0.2)


def test_recommend_horizon_monotone():
    assert "ngay" in recommend_horizon(0.005)[2] or "1 giờ" in recommend_horizon(0.005)[2]
    assert "thỏa thuận" in recommend_horizon(0.3)[2]
