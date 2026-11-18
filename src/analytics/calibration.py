"""Hiệu chuẩn hệ số k của luật căn bậc hai từ dữ liệu tự thu.

Cách làm (minh bạch, không nhìn trước tương lai):
- Quan sát = (mã, ngày, bin 15'):  y = |lợi suất trong bin| (bps),
                                   x = σ_daily × sqrt(V_bin / ADV) × 10⁴
  với σ_daily, ADV tính từ dữ liệu NGÀY TRƯỚC ngày quan sát (cửa sổ 20 phiên).
- Mô hình: y = k·x + ε  → k = Σxy / Σx²  (OLS qua gốc), kèm k theo median(y/x) làm đối chứng bền.
- Lưu ý phương pháp: dùng khối lượng gộp của bin thay cho khối lượng "siêu lệnh" (metaorder) của một
  nhà đầu tư → k có xu hướng ước lượng CAO hơn tác động của một lệnh đơn lẻ (xem Bouchaud et al. 2018).
  Đây là giới hạn được nêu trong báo cáo; k vẫn hữu ích để so sánh tương đối giữa các mã.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from data.storage import Storage
from finance.impact import BPS, DEFAULT_K, average_daily_volume, daily_volatility
from finance.volume_profile import assign_bin


@dataclass
class CalibrationResult:
    k_ols: float
    k_median: float
    n_obs: int
    r2: float
    dates: list[str]


def build_observations(storage: Storage, symbols: list[str], bin_minutes: int = 15,
                       min_daily: int = 10) -> pd.DataFrame:
    """Tập quan sát [symbol, trading_date, bin, abs_ret_bps, x, sigma, adv, bin_volume]."""
    rows = []
    for sym in symbols:
        daily = storage.load_daily(sym)
        bars = storage.load_bars(sym)
        if daily.empty or bars.empty:
            continue
        daily = daily.sort_values("trading_date").reset_index(drop=True)
        bars = bars.dropna(subset=["open", "close", "volume"]).copy()
        bars["bin"] = assign_bin(bars["ts"], bin_minutes)
        bars = bars.dropna(subset=["bin"])
        for d, day_bars in bars.groupby("trading_date"):
            hist = daily[daily["trading_date"] < d]  # chỉ dùng quá khứ
            if len(hist) < min_daily:
                continue
            sigma, adv = daily_volatility(hist), average_daily_volume(hist)
            if not (adv > 0) or np.isnan(sigma) or sigma <= 0:
                continue
            g = day_bars.sort_values("ts").groupby("bin")
            agg = pd.DataFrame({"open": g["open"].first(), "close": g["close"].last(),
                                "volume": g["volume"].sum()})
            agg = agg[(agg["volume"] > 0) & (agg["open"] > 0)]
            for b, r in agg.iterrows():
                y = abs(r["close"] / r["open"] - 1) * BPS
                x = sigma * np.sqrt(r["volume"] / adv) * BPS
                rows.append({"symbol": sym, "trading_date": d, "bin": b, "abs_ret_bps": y,
                             "x": x, "sigma": sigma, "adv": adv, "bin_volume": r["volume"]})
    return pd.DataFrame(rows)


def fit_k(obs: pd.DataFrame) -> CalibrationResult:
    if obs is None or obs.empty or len(obs) < 20:
        return CalibrationResult(DEFAULT_K, DEFAULT_K, 0 if obs is None else len(obs), float("nan"), [])
    x, y = obs["x"].to_numpy(), obs["abs_ret_bps"].to_numpy()
    mask = (x > 0) & np.isfinite(y)
    x, y = x[mask], y[mask]
    if len(x) < 20:
        return CalibrationResult(DEFAULT_K, DEFAULT_K, len(x), float("nan"), [])
    k_ols = float((x * y).sum() / (x * x).sum())
    k_med = float(np.median(y / x))
    resid = y - k_ols * x
    # R² "uncentered" — chuẩn cho hồi quy qua gốc (không có hệ số chặn)
    r2 = 1 - float((resid ** 2).sum()) / float((y ** 2).sum() or np.nan)
    return CalibrationResult(k_ols, k_med, int(len(x)), r2, sorted(obs["trading_date"].unique().tolist()))


def calibrate(storage: Storage, symbols: list[str]) -> tuple[CalibrationResult, pd.DataFrame]:
    obs = build_observations(storage, symbols)
    return fit_k(obs), obs
