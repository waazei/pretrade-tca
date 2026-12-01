"""Kiểm chứng ngoài mẫu (walk-forward) — bằng chứng cho Tiêu chí 6.

1. Hiệu chuẩn k:  tách theo thời gian (train = các phiên đầu, test = các phiên sau),
                  so MAE dự báo |lợi suất bin| của k hiệu chuẩn với k mặc định 0.6.
2. Mô phỏng chia lệnh: trên từng phiên test, mô phỏng (a) lịch VWAP và (b) dồn lệnh ở bin đầu;
                  đo độ lệch giá khớp so với VWAP ngày (tracking error) và tỷ lệ khớp.
   Giới hạn: lệnh được giả định khớp tại VWAP của từng khung, tối đa 25% KL khung, KHÔNG có phản ứng giá do
   chính lệnh. Vì lịch VWAP được dựng để bám hồ sơ khối lượng, việc nó bám VWAP ngày sát hơn là điều kỳ vọng
   theo thiết kế — kết quả cho biết độ bám benchmark, không phải số bps tiết kiệm trên thị trường thật.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from data.storage import Storage
from finance.impact import DEFAULT_K, average_daily_volume, daily_volatility
from finance.schedule import round_order_qty, vwap_schedule
from finance.simulate import simulate_execution
from finance.volume_profile import intraday_volume_profile

from .calibration import build_observations, fit_k


@dataclass
class WalkForwardK:
    train_dates: list[str]
    test_dates: list[str]
    k_train: float
    mae_calibrated: float
    mae_default: float
    n_test: int


def walk_forward_k(obs: pd.DataFrame, train_frac: float = 0.7) -> WalkForwardK | None:
    if obs is None or obs.empty:
        return None
    dates = sorted(obs["trading_date"].unique())
    if len(dates) < 4:
        return None
    cut = max(2, int(len(dates) * train_frac))
    train_d, test_d = dates[:cut], dates[cut:]
    train, test = obs[obs["trading_date"].isin(train_d)], obs[obs["trading_date"].isin(test_d)]
    k = fit_k(train).k_ols
    mae_c = float((test["abs_ret_bps"] - k * test["x"]).abs().mean())
    mae_d = float((test["abs_ret_bps"] - DEFAULT_K * test["x"]).abs().mean())
    return WalkForwardK(train_d, test_d, k, mae_c, mae_d, len(test))


def schedule_value_test(storage: Storage, symbol: str, order_frac_adv: float = 0.02,
                        train_frac: float = 0.7, max_participation: float = 0.25) -> pd.DataFrame:
    """Với mỗi phiên test: hồ sơ KL ước lượng từ phiên train → lịch VWAP → mô phỏng.
    Trả về bảng [date, side, scheduled_vs_vwap_bps, lumped_vs_vwap_bps, fill_ratio]."""
    bars = storage.load_bars(symbol)
    daily = storage.load_daily(symbol)
    if bars.empty or daily.empty:
        return pd.DataFrame()
    dates = sorted(bars["trading_date"].unique())
    if len(dates) < 4:
        return pd.DataFrame()
    cut = max(3, int(len(dates) * train_frac))
    train_bars = bars[bars["trading_date"].isin(dates[:cut])]
    profile = intraday_volume_profile(train_bars)
    if profile.empty:
        return pd.DataFrame()
    rows = []
    for d in dates[cut:]:
        hist = daily[daily["trading_date"] < d]
        adv = average_daily_volume(hist)
        if not adv > 0:
            continue
        qty = round_order_qty(order_frac_adv * adv)
        sched = vwap_schedule(qty, profile, "09:00", "14:45")
        day = bars[bars["trading_date"] == d]
        off = daily.loc[daily["trading_date"] == d, "vwap"] if "vwap" in daily else pd.Series(dtype=float)
        official = float(off.iloc[0]) if len(off) and pd.notna(off.iloc[0]) else None
        for side in ("buy", "sell"):
            # taker_cost_bps = 0: không cộng nửa spread (như nhau cho hai cách); chỉ đo độ bám VWAP ngày
            s = simulate_execution(sched, day, side, max_participation=max_participation, taker_cost_bps=0.0)
            lump = sched.copy(); lump["qty"] = 0.0; lump.loc[lump.index[0], "qty"] = qty
            l = simulate_execution(lump, day, side, max_participation=max_participation, taker_cost_bps=0.0)
            sign = 1 if side == "buy" else -1
            rows.append({"date": d, "side": side, "qty": qty,
                         "scheduled_vs_vwap_bps": s.slippage_vs_vwap_bps,
                         "lumped_vs_vwap_bps": l.slippage_vs_vwap_bps,
                         # đối chiếu VWAP chính thức của SSI (securitiesSummary.average_price)
                         "official_vwap": official,
                         "bars_vs_official_vwap_bps": (s.day_vwap / official - 1) * 1e4
                         if official and s.day_vwap else None,
                         "scheduled_vs_official_bps": sign * (s.avg_fill_price / official - 1) * 1e4
                         if official and s.avg_fill_price else None,
                         "scheduled_fill_ratio": s.fill_ratio, "lumped_fill_ratio": l.fill_ratio})
    return pd.DataFrame(rows)


ADJ_OUTLIER_BPS = 100.0   # |VWAP nến − VWAP chính thức| > 1%: thường là ngày giá bị điều chỉnh (cổ tức/quyền)


def summarize_schedule_test(df: pd.DataFrame) -> dict:
    """Tóm tắt 1 mã. Mỗi phiên mô phỏng cả lệnh MUA và BÁN với cùng lịch; trượt giá hai chiều đối xứng
    nên trung bình CÓ DẤU luôn ≈ 0 — chỉ báo độ lớn |trượt giá| và độ phân tán."""
    if df.empty:
        return {}
    sch, lum = df["scheduled_vs_vwap_bps"], df["lumped_vs_vwap_bps"]
    # mã không có VWAP chính thức → cột toàn None (kiểu object); ép về số để abs() không lỗi
    bars_off = pd.to_numeric(df["bars_vs_official_vwap_bps"], errors="coerce")
    off_bars = bars_off.abs().dropna()
    off_sch = pd.to_numeric(df["scheduled_vs_official_bps"], errors="coerce").abs().dropna()
    return {
        "n": int(len(df)),
        "sessions": int(df["date"].nunique()),
        "scheduled_abs_mean_bps": float(sch.abs().mean()),
        "lumped_abs_mean_bps": float(lum.abs().mean()),
        "scheduled_std_bps": float(sch.std(ddof=1)) if len(df) > 1 else float("nan"),
        "lumped_std_bps": float(lum.std(ddof=1)) if len(df) > 1 else float("nan"),
        "scheduled_fill_mean": float(df["scheduled_fill_ratio"].mean()),
        "lumped_fill_mean": float(df["lumped_fill_ratio"].mean()),
        # |VWAP từ nến − VWAP chính thức|: kiểm tra độ đầy đủ của nến. Dùng median để 1 ngày điều chỉnh giá
        # (nến lịch sử của SSI đã điều chỉnh cổ tức, VWAP chính thức thì không) không làm lệch cả mã.
        "bars_vs_official_median_bps": float(off_bars.median()) if len(off_bars) else float("nan"),
        "scheduled_vs_official_median_bps": float(off_sch.median()) if len(off_sch) else float("nan"),
        "adj_days": int(bars_off[df["side"] == df["side"].iloc[0]].abs().gt(ADJ_OUTLIER_BPS).sum()),
    }
