import math

import pandas as pd
import pytest

from finance.spread import add_spread_columns, effective_spread_bps, half_spread_bps, quoted_spread_bps


def test_quoted_spread_basic():
    # bid 99.900, ask 100.100 → mid 100.000 → spread 200/100.000 = 20 bps
    assert quoted_spread_bps(99_900, 100_100) == pytest.approx(20.0)
    assert half_spread_bps(99_900, 100_100) == pytest.approx(10.0)


def test_effective_spread():
    # khớp ở 100.050 với mid 100.000 → 2×50/100.000 = 10 bps
    assert effective_spread_bps(100_050, 100_000) == pytest.approx(10.0)


def test_invalid_prices_raise():
    with pytest.raises(ValueError):
        quoted_spread_bps(0, 100)
    with pytest.raises(ValueError):
        effective_spread_bps(100, 0)


def test_add_spread_columns_drops_crossed_and_missing():
    df = pd.DataFrame({
        "bid_px1": [99_900, None, 100_200],
        "ask_px1": [100_100, 100_100, 100_100],  # dòng 2 thiếu bid, dòng 3 sổ chéo
    })
    out = add_spread_columns(df)
    assert len(out) == 1
    assert out["spread_bps"].iloc[0] == pytest.approx(20.0)


def test_add_spread_columns_empty():
    out = add_spread_columns(pd.DataFrame(columns=["bid_px1", "ask_px1"]))
    assert out.empty and "spread_bps" in out.columns
