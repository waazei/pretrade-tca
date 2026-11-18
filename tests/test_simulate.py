import pandas as pd
import pytest

from finance.simulate import immediate_execution_vs_scheduled, simulate_execution
from finance.schedule import vwap_schedule
from finance.volume_profile import intraday_volume_profile


def test_scheduled_execution_tracks_day_vwap(bars_3days):
    p = intraday_volume_profile(bars_3days)
    day = bars_3days[bars_3days["trading_date"] == "2026-11-12"]
    qty = 0.02 * day["volume"].sum()
    sched = vwap_schedule(round(qty / 100) * 100, p, "09:00", "15:00")
    res = simulate_execution(sched, day, "buy", max_participation=0.5)
    assert res.fill_ratio == pytest.approx(1.0)
    assert res.day_vwap is not None and res.avg_fill_price is not None
    # rải theo đúng hồ sơ của chính ngày đó → gần VWAP ngày (< 5 bps)
    assert abs(res.slippage_vs_vwap_bps) < 5


def test_taker_cost_shifts_price(bars_3days):
    p = intraday_volume_profile(bars_3days)
    day = bars_3days[bars_3days["trading_date"] == "2026-11-12"]
    sched = vwap_schedule(10_000, p, "09:00", "15:00")
    a = simulate_execution(sched, day, "buy", taker_cost_bps=0)
    b = simulate_execution(sched, day, "buy", taker_cost_bps=10)
    assert b.slippage_vs_vwap_bps == pytest.approx(a.slippage_vs_vwap_bps + 10, abs=0.05)
    c = simulate_execution(sched, day, "sell", taker_cost_bps=10)
    assert c.avg_fill_price < a.avg_fill_price  # bán: giá khớp thấp hơn


def test_participation_cap_carries_over(bars_3days):
    p = intraday_volume_profile(bars_3days)
    day = bars_3days[bars_3days["trading_date"] == "2026-11-12"]
    sched = vwap_schedule(day["volume"].sum(), p, "09:00", "15:00")  # = 100% KL ngày
    res = simulate_execution(sched, day, "buy", max_participation=0.1)
    assert res.fill_ratio == pytest.approx(0.1, abs=0.02)
    assert (res.fills["filled"] <= 0.1 * res.fills["market_volume"] + 1e-6).all()


def test_lumped_vs_scheduled(bars_3days):
    p = intraday_volume_profile(bars_3days)
    day = bars_3days[bars_3days["trading_date"] == "2026-11-12"]
    sched = vwap_schedule(50_000, p, "09:00", "15:00")
    out = immediate_execution_vs_scheduled(sched, day, "buy", max_participation=0.25)
    assert out["lumped"].fills["filled"].iloc[0] > 0
    assert out["scheduled"].fill_ratio >= out["lumped"].fill_ratio


def test_empty_market_data(bars_3days):
    p = intraday_volume_profile(bars_3days)
    sched = vwap_schedule(1_000, p, "09:00", "15:00")
    res = simulate_execution(sched, pd.DataFrame(), "buy")
    assert res.filled_qty == 0 and res.avg_fill_price is None


def test_missing_bins_are_noted(bars_3days):
    p = intraday_volume_profile(bars_3days)
    day = bars_3days[(bars_3days["trading_date"] == "2026-11-12") & (bars_3days["ts"].dt.hour >= 10)]
    sched = vwap_schedule(10_000, p, "09:00", "15:00")
    res = simulate_execution(sched, day, "buy", max_participation=1.0)
    assert (res.fills["note"] == "không có dữ liệu").sum() >= 4  # 09:00..09:45 thiếu
    assert res.fill_ratio == pytest.approx(1.0)  # phần thiếu được dồn sang bin sau


def test_summary_without_official_vwap():
    """Mã không có VWAP chính thức (cột toàn None) không được làm calibrate dừng."""
    import pandas as pd
    from analytics.evaluation import summarize_schedule_test
    df = pd.DataFrame({"date": ["2026-11-10", "2026-11-10"], "side": ["buy", "sell"],
                       "scheduled_vs_vwap_bps": [5.0, -5.0], "lumped_vs_vwap_bps": [40.0, -40.0],
                       "scheduled_fill_ratio": [1.0, 1.0], "lumped_fill_ratio": [1.0, 1.0],
                       "bars_vs_official_vwap_bps": [None, None], "scheduled_vs_official_bps": [None, None]})
    s = summarize_schedule_test(df)
    assert s["scheduled_abs_mean_bps"] == 5.0 and s["adj_days"] == 0
    assert s["bars_vs_official_median_bps"] != s["bars_vs_official_median_bps"]  # NaN
