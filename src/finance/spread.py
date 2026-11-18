"""Chênh lệch mua–bán (spread).

Công thức (đơn vị bps = 1/10.000):
- mid                = (bid1 + ask1) / 2
- quoted spread      = (ask1 − bid1) / mid × 10⁴
- half spread        = quoted / 2  → chi phí tối thiểu khi "lấy" thanh khoản ngay
- effective spread   = 2 × |p_trade − mid| / mid × 10⁴  (Lee–Ready style, đo chi phí thực)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BPS = 10_000.0


def mid_price(bid: float, ask: float) -> float:
    if bid is None or ask is None or bid <= 0 or ask <= 0:
        raise ValueError("bid/ask phải dương")
    return (bid + ask) / 2.0


def quoted_spread_bps(bid: float, ask: float) -> float:
    m = mid_price(bid, ask)
    return (ask - bid) / m * BPS


def half_spread_bps(bid: float, ask: float) -> float:
    return quoted_spread_bps(bid, ask) / 2.0


def effective_spread_bps(trade_price: float, mid: float) -> float:
    if mid <= 0:
        raise ValueError("mid phải dương")
    return 2.0 * abs(trade_price - mid) / mid * BPS


def add_spread_columns(quotes: pd.DataFrame) -> pd.DataFrame:
    """Thêm cột mid, spread_bps vào DataFrame quotes (bỏ dòng thiếu bid1/ask1 hoặc sổ chéo)."""
    if quotes.empty:
        return quotes.assign(mid=np.nan, spread_bps=np.nan)
    q = quotes.copy()
    ok = q["bid_px1"].gt(0) & q["ask_px1"].gt(0) & (q["ask_px1"] >= q["bid_px1"])
    q = q[ok].copy()
    q["mid"] = (q["bid_px1"] + q["ask_px1"]) / 2
    q["spread_bps"] = (q["ask_px1"] - q["bid_px1"]) / q["mid"] * BPS
    return q


def time_weighted_spread_bps(quotes: pd.DataFrame) -> float:
    """Spread trung bình theo trọng số thời gian (mỗi quote "sống" tới quote kế tiếp)."""
    q = add_spread_columns(quotes)
    if len(q) < 2:
        return float(q["spread_bps"].mean()) if not q.empty else float("nan")
    q = q.sort_values("ts")
    dur = q["ts"].shift(-1) - q["ts"]
    w = dur.dt.total_seconds().fillna(0).clip(lower=0, upper=600).to_numpy()  # cắt khoảng nghỉ trưa
    if w.sum() == 0:
        return float(q["spread_bps"].mean())
    return float(np.average(q["spread_bps"].to_numpy(), weights=w))
