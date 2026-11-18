"""Hồ sơ khối lượng trong ngày (intraday volume profile).

Khung thời gian: chia phiên thành các bin 15 phút khớp với cấu trúc phiên HOSE/HNX:
  09:00–09:15 (ATO) … 11:15–11:30 | 13:00–13:15 … 14:30–14:45 (ATC)
Với mỗi ngày: share_bin = vol_bin / vol_ngày; hồ sơ = MEDIAN share theo ngày (bền với ngày bất thường),
chuẩn hóa lại để tổng = 1. Bin thiếu dữ liệu trong một ngày được coi là 0 (ghi nhận số ngày có dữ liệu).
"""
from __future__ import annotations

from datetime import time

import numpy as np
import pandas as pd

MORNING = (time(9, 0), time(11, 30))
AFTERNOON = (time(13, 0), time(14, 45))


def session_bins(bin_minutes: int = 15) -> list[str]:
    bins: list[str] = []
    for start, end in (MORNING, AFTERNOON):
        t = start.hour * 60 + start.minute
        e = end.hour * 60 + end.minute
        while t < e:
            bins.append(f"{t // 60:02d}:{t % 60:02d}")
            t += bin_minutes
    return bins


# Lần khớp chốt phiên được SSI đóng dấu đúng phút kết thúc: 11:30 (hết phiên sáng) và 14:45 (khớp ATC).
# Gộp chúng vào khung cuối của phiên tương ứng, nếu không khối lượng ATC sẽ bị loại khỏi hồ sơ.
SESSION_END_PRINTS = (11 * 60 + 30, 14 * 60 + 45)


def assign_bin(ts: pd.Series, bin_minutes: int = 15) -> pd.Series:
    """Gán nhãn bin 'HH:MM' cho chuỗi timestamp (tz VN). Ngoài giờ → NaN.
    Phút 11:30 và 14:45 (khớp chốt phiên/ATC) thuộc khung cuối của phiên đó."""
    minutes = ts.dt.hour * 60 + ts.dt.minute
    minutes = minutes.where(~minutes.isin(SESSION_END_PRINTS), minutes - 1)
    floored = (minutes // bin_minutes) * bin_minutes
    label = floored.apply(lambda m: f"{m // 60:02d}:{m % 60:02d}")
    valid = set(session_bins(bin_minutes))
    return label.where(label.isin(valid))


def intraday_volume_profile(bars: pd.DataFrame, bin_minutes: int = 15,
                            min_days: int = 3) -> pd.DataFrame:
    """Trả về DataFrame [bin, share, n_days, mean_volume]. share tổng = 1."""
    cols = ["bin", "share", "n_days", "mean_volume"]
    if bars is None or bars.empty:
        return pd.DataFrame(columns=cols)
    b = bars.dropna(subset=["volume"]).copy()
    b["bin"] = assign_bin(b["ts"], bin_minutes)
    b = b.dropna(subset=["bin"])
    if b.empty:
        return pd.DataFrame(columns=cols)

    per_day = b.groupby(["trading_date", "bin"])["volume"].sum().unstack("bin")
    per_day = per_day.reindex(columns=session_bins(bin_minutes)).fillna(0.0)
    day_tot = per_day.sum(axis=1)
    per_day = per_day[day_tot > 0]
    if len(per_day) < min_days:
        return pd.DataFrame(columns=cols)
    shares = per_day.div(per_day.sum(axis=1), axis=0)
    med = shares.median(axis=0)
    if med.sum() <= 0:
        return pd.DataFrame(columns=cols)
    med = med / med.sum()
    out = pd.DataFrame({
        "bin": med.index, "share": med.values,
        "n_days": (per_day > 0).sum(axis=0).reindex(med.index).values,
        "mean_volume": per_day.mean(axis=0).reindex(med.index).values,
    })
    return out.reset_index(drop=True)


def profile_window(profile: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    """Cắt hồ sơ theo cửa sổ [start, end) nhãn 'HH:MM' và chuẩn hóa lại tổng = 1."""
    p = profile[(profile["bin"] >= start) & (profile["bin"] < end)].copy()
    if p.empty or p["share"].sum() <= 0:
        return p
    p["share"] = p["share"] / p["share"].sum()
    return p.reset_index(drop=True)


def u_shape_score(profile: pd.DataFrame) -> float:
    """Tỷ lệ KL ở bin đầu + bin cuối so với trung bình bin — >2 là U-shape rõ."""
    if profile.empty:
        return float("nan")
    s = profile["share"].to_numpy()
    return float((s[0] + s[-1]) / 2 / s.mean())
