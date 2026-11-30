import math

import numpy as np
import pandas as pd
import pytest

from finance.impact import (amihud_illiquidity, average_daily_volume, daily_volatility, estimate_cost,
                            kyle_lambda, liquidity_tier, sqrt_impact_bps)


def test_sqrt_impact_formula():
    # k=0.6, σ=2%, Q/ADV=4% → 0.6×0.02×0.2 = 0.0024 → 24 bps
    assert sqrt_impact_bps(0.02, 4_000, 100_000, k=0.6) == pytest.approx(24.0)


def test_sqrt_impact_scales_with_sqrt():
    a = sqrt_impact_bps(0.02, 1_000, 100_000)
    b = sqrt_impact_bps(0.02, 4_000, 100_000)
    assert b == pytest.approx(2 * a)


def test_sqrt_impact_edge_cases():
    assert sqrt_impact_bps(0.02, 0, 100_000) == 0.0
    assert math.isnan(sqrt_impact_bps(0.02, 100, 0))
    assert math.isnan(sqrt_impact_bps(float("nan"), 100, 1000))


def test_estimate_cost_components():
    est = estimate_cost(qty=4_000, adv=100_000, sigma_daily=0.02, half_spread=10.0, k=0.6)
    assert est.impact_bps == pytest.approx(24.0)
    assert est.total_bps == pytest.approx(34.0)
    assert est.participation_of_adv == pytest.approx(0.04)
    assert est.total_value_cost(price=50_000) == pytest.approx(34 / 1e4 * 4_000 * 50_000)


def test_liquidity_tiers():
    assert liquidity_tier(0.005).startswith("nhỏ")
    assert liquidity_tier(0.03).startswith("vừa")
    assert liquidity_tier(0.10).startswith("lớn")
    assert liquidity_tier(0.5).startswith("rất lớn")
    assert liquidity_tier(float("nan")) == "không xác định"


def test_daily_stats():
    d = pd.DataFrame({"close": [100, 101, 102, 101, 103, 104, 103, 105], "volume": [1000] * 8,
                      "value": [1e8] * 8, "trading_date": [f"2026-11-{i:02d}" for i in range(1, 9)]})
    assert average_daily_volume(d) == 1000
    assert daily_volatility(d) == pytest.approx(np.log(d["close"]).diff().dropna().std(ddof=1))
    assert amihud_illiquidity(d) > 0


def test_daily_stats_insufficient():
    d = pd.DataFrame({"close": [100, 101], "volume": [1, 2], "value": [1, 2]})
    assert math.isnan(daily_volatility(d))
    assert math.isnan(amihud_illiquidity(d))


def test_kyle_lambda_recovers_slope(bars_3days):
    # Xây nến nhân tạo: Δp/p (bps) = 5 × dòng lệnh có dấu (tỷ VND) → λ ≈ 5
    rng = np.random.default_rng(0)
    b = bars_3days.copy()
    price = 100_000.0
    closes, opens = [], []
    for i in range(len(b)):
        vol = float(b["volume"].iloc[i])
        sign = 1 if rng.random() < 0.5 else -1
        flow_bn = sign * vol * price / 1e9
        opens.append(price)
        price = price * (1 + 5 * flow_bn / 1e4)
        closes.append(price if sign > 0 else price)  # close > open khi sign>0
        # đảm bảo dấu tick khớp với hướng giá
        if sign < 0 and closes[-1] >= opens[-1]:
            closes[-1] = opens[-1] - 1
    b["open"], b["close"] = opens, closes
    res = kyle_lambda(b)
    assert res.n > 100
    assert res.lam_bps_per_bn == pytest.approx(5.0, rel=0.25)


def test_kyle_lambda_insufficient():
    b = pd.DataFrame({"open": [1, 2], "close": [1, 2], "volume": [1, 1], "ts": pd.to_datetime(["2026-01-01", "2026-01-02"]),
                      "trading_date": ["2026-01-01", "2026-01-02"]})
    assert math.isnan(kyle_lambda(b).lam_bps_per_bn)


def test_kyle_lambda_constant_flow_is_nan_not_error(bars_3days):
    """Mã nằm trần cả kỳ: close = open = close trước ở mọi nến → dòng lệnh có dấu = 0 → λ = NaN, không ném lỗi."""
    b = bars_3days.copy()
    b["open"] = b["close"] = b["high"] = b["low"] = 107_000.0
    res = kyle_lambda(b)
    assert math.isnan(res.lam_bps_per_bn) and math.isnan(res.t_stat) and res.n > 100
