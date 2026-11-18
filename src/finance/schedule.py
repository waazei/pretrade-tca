"""Lịch chia lệnh.

- VWAP schedule: chia Q theo tỷ trọng hồ sơ khối lượng trong cửa sổ thực thi
  → lệnh con bám theo "nhịp" thị trường, kỳ vọng giá khớp ≈ VWAP cửa sổ.
- POV (percentage of volume): mỗi bin đặt tối đa `participation` × KL kỳ vọng của bin;
  nếu hết cửa sổ mà chưa xong → báo phần dư và gợi ý kéo dài sang phiên sau.
Khối lượng làm tròn theo lô 100 (quy định lô chẵn HOSE/HNX); phần dư dồn vào bin cuối.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .volume_profile import profile_window

LOT = 100


def _round_lots(x: float, lot: int = LOT) -> float:
    return float(int(x // lot) * lot)


def vwap_schedule(total_qty: float, profile: pd.DataFrame, start: str, end: str,
                  lot: int = LOT) -> pd.DataFrame:
    """Trả về DataFrame [bin, share, qty]. Tổng qty == total_qty (làm tròn lô, dư dồn bin cuối)."""
    if total_qty <= 0:
        raise ValueError("total_qty phải > 0")
    p = profile_window(profile, start, end)
    if p.empty:
        return pd.DataFrame(columns=["bin", "share", "qty"])
    raw = p["share"].to_numpy() * total_qty
    qty = np.array([_round_lots(x, lot) for x in raw])
    remainder = total_qty - qty.sum()
    qty[-1] += remainder  # dồn phần dư (có thể lẻ lô nếu total_qty lẻ lô — người dùng tự xử lý)
    return pd.DataFrame({"bin": p["bin"], "share": p["share"], "qty": qty}).reset_index(drop=True)


def pov_schedule(total_qty: float, expected_volume: pd.DataFrame, participation: float,
                 start: str, end: str, lot: int = LOT) -> pd.DataFrame:
    """expected_volume: DataFrame [bin, mean_volume]. participation ∈ (0,1].
    Trả về [bin, expected_volume, qty, cum_qty, remaining]."""
    if not 0 < participation <= 1:
        raise ValueError("participation phải trong (0, 1]")
    ev = expected_volume[(expected_volume["bin"] >= start) & (expected_volume["bin"] < end)]
    rows, remaining = [], float(total_qty)
    for _, r in ev.iterrows():
        cap = _round_lots(participation * float(r["mean_volume"]), lot)
        q = min(cap, remaining)
        remaining -= q
        rows.append({"bin": r["bin"], "expected_volume": float(r["mean_volume"]), "qty": q,
                     "cum_qty": total_qty - remaining, "remaining": remaining})
    return pd.DataFrame(rows)


def required_participation(total_qty: float, expected_volume: pd.DataFrame,
                           start: str, end: str) -> float:
    """Tỷ lệ tham gia cần thiết để hoàn tất Q trong cửa sổ (Q / KL kỳ vọng cửa sổ)."""
    ev = expected_volume[(expected_volume["bin"] >= start) & (expected_volume["bin"] < end)]
    tot = float(ev["mean_volume"].sum())
    return total_qty / tot if tot > 0 else float("inf")


def recommend_horizon(q_over_adv: float) -> tuple[str, str, str]:
    """Gợi ý cửa sổ thực thi theo Q/ADV (quy tắc nghiệp vụ, giải thích trong báo cáo):
    <1%: thực thi ngay; 1–5%: 1 buổi; 5–20%: cả ngày; >20%: nhiều ngày / thỏa thuận."""
    if np.isnan(q_over_adv):
        return "09:00", "14:45", "không xác định"
    if q_over_adv < 0.01:
        return "09:15", "10:15", "thực thi trong ~1 giờ"
    if q_over_adv < 0.05:
        return "09:15", "11:30", "thực thi trong một buổi"
    if q_over_adv < 0.20:
        return "09:00", "14:45", "rải cả ngày (VWAP)"
    return "09:00", "14:45", "cần nhiều phiên hoặc giao dịch thỏa thuận (≥20.000 cp)"
