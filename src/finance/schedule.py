"""Lịch chia lệnh.

- VWAP schedule: chia Q theo tỷ trọng hồ sơ khối lượng trong cửa sổ thực thi
  → lệnh con bám theo "nhịp" thị trường, kỳ vọng giá khớp ≈ VWAP cửa sổ.
- POV (percentage of volume): mỗi bin đặt tối đa `participation` × KL kỳ vọng của bin;
  nếu hết cửa sổ mà chưa xong → báo phần dư và gợi ý kéo dài sang phiên sau.
Khối lượng lệnh Q được làm tròn về bội số lô 100 MỘT LẦN (`round_order_qty`) rồi dùng chung cho VWAP, POV,
ăn sổ lệnh và chi phí. Lịch VWAP chia lô theo phương pháp phần dư lớn nhất (largest remainder): mọi lệnh con
là bội số 100 và tổng đúng bằng Q, phần dư không dồn hết vào bin cuối.
VWAP không có trần tham gia theo định nghĩa → `participation_breaches` báo các khung vượt trần để người dùng
chuyển sang POV.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .volume_profile import profile_window

LOT = 100


def _round_lots(x: float, lot: int = LOT) -> float:
    return float(int(x // lot) * lot)


def round_order_qty(qty: float, lot: int = LOT) -> float:
    """Khối lượng lệnh hợp lệ: làm tròn tới lô chẵn gần nhất (nửa lô làm tròn lên), tối thiểu 1 lô."""
    if qty is None or not np.isfinite(qty) or qty <= 0:
        raise ValueError("qty phải > 0")
    return float(max(lot, np.floor(qty / lot + 0.5) * lot))


def vwap_schedule(total_qty: float, profile: pd.DataFrame, start: str, end: str,
                  lot: int = LOT) -> pd.DataFrame:
    """Trả về DataFrame [bin, share, qty]; mọi qty là bội số `lot` và tổng == total_qty.

    total_qty phải là bội số lô (dùng `round_order_qty`). Số lô của từng bin = phần nguyên của share × số lô;
    các lô còn thiếu được cấp lần lượt cho bin có phần thập phân lớn nhất (Hamilton / largest remainder).
    """
    if total_qty <= 0:
        raise ValueError("total_qty phải > 0")
    n_lots = int(round(total_qty / lot))
    if n_lots * lot != total_qty:
        raise ValueError(f"total_qty phải là bội số của {lot} — dùng round_order_qty()")
    p = profile_window(profile, start, end)
    if p.empty:
        return pd.DataFrame(columns=["bin", "share", "qty"])
    raw = p["share"].to_numpy() * n_lots
    lots = np.floor(raw).astype(int)
    short = n_lots - int(lots.sum())
    if short > 0:
        order = np.argsort(-(raw - lots), kind="stable")   # phần dư lớn nhất trước; hòa → bin sớm hơn
        lots[order[:short]] += 1
    return pd.DataFrame({"bin": p["bin"], "share": p["share"], "qty": lots.astype(float) * lot}).reset_index(drop=True)


def participation_breaches(schedule: pd.DataFrame, expected_volume: pd.DataFrame,
                           participation: float) -> pd.DataFrame:
    """Các khung mà lệnh con vượt `participation` × KL kỳ vọng: [bin, qty, expected_volume, rate]."""
    cols = ["bin", "qty", "expected_volume", "rate"]
    if schedule is None or schedule.empty or expected_volume is None or expected_volume.empty:
        return pd.DataFrame(columns=cols)
    m = schedule[["bin", "qty"]].merge(expected_volume[["bin", "mean_volume"]], on="bin", how="left")
    m = m.rename(columns={"mean_volume": "expected_volume"})
    m["rate"] = m["qty"] / m["expected_volume"].where(m["expected_volume"] > 0)
    over = m[(m["qty"] > 0) & ((m["rate"] > participation + 1e-12) | m["rate"].isna())]
    return over[cols].reset_index(drop=True)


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


# ------------------------------------------------------------------ lịch nhiều phiên từ một thời điểm bất kỳ
SESSION_END = "15:00"      # nhãn kết thúc phiên dùng trong giao diện (khung cuối 14:30–14:45 gồm ATC)


def build_horizon(profile: pd.DataFrame, start_bin: str, end_bin: str = SESSION_END, n_sessions: int = 1,
                  first_bin_fraction: float = 1.0, today_scale: float = 1.0) -> pd.DataFrame:
    """Các khung 15 phút trong cửa sổ thực thi kéo dài `n_sessions` phiên.

    Phiên 0 (phiên hiện tại hoặc phiên kế tiếp) bắt đầu từ `start_bin`; phiên cuối kết thúc trước `end_bin`;
    các phiên ở giữa lấy đủ cả ngày. Khối lượng kỳ vọng mỗi khung = KL bình quân của khung (hồ sơ lịch sử);
    riêng phiên 0 nhân `today_scale` (thanh khoản hôm nay so với bình thường) và khung đầu chỉ tính phần
    thời gian còn lại `first_bin_fraction`.
    Trả về [session, bin, key, expected_volume]; key = "P<session> HH:MM" để vẽ biểu đồ.
    """
    cols = ["session", "bin", "key", "expected_volume"]
    if profile is None or profile.empty or n_sessions < 1:
        return pd.DataFrame(columns=cols)
    bins = profile["bin"].tolist()
    vol = dict(zip(profile["bin"], profile["mean_volume"].astype(float)))
    rows = []
    for s in range(n_sessions):
        lo = start_bin if s == 0 else bins[0]
        hi = end_bin if s == n_sessions - 1 else SESSION_END
        for b in bins:
            if lo <= b < hi:
                v = vol.get(b, 0.0)
                if v <= 0:          # khung không có khớp lệnh trong lịch sử (09:00–09:15 là ATO, khớp ghi ở 09:15)
                    continue
                if s == 0:
                    v *= today_scale
                    if b == start_bin:
                        v *= float(np.clip(first_bin_fraction, 0.0, 1.0))
                rows.append({"session": s, "bin": b, "key": f"P{s} {b}" if n_sessions > 1 else b,
                             "expected_volume": float(max(v, 0.0))})
    return pd.DataFrame(rows, columns=cols)


def allocate_lots(total_qty: float, weights: np.ndarray, lot: int = LOT) -> np.ndarray:
    """Chia total_qty (bội số lô) theo trọng số, mọi phần là bội số lô, tổng đúng bằng total_qty."""
    w = np.asarray(weights, dtype=float)
    n_lots = int(round(total_qty / lot))
    if w.size == 0 or w.sum() <= 0:
        return np.zeros_like(w)
    raw = w / w.sum() * n_lots
    lots = np.floor(raw).astype(int)
    short = n_lots - int(lots.sum())
    if short > 0:
        order = np.argsort(-(raw - lots), kind="stable")
        lots[order[:short]] += 1
    return lots.astype(float) * lot


def horizon_schedule(total_qty: float, horizon: pd.DataFrame, participation: float,
                     lot: int = LOT) -> pd.DataFrame:
    """Lịch VWAP và POV trên cửa sổ nhiều phiên.

    Thêm vào `horizon`: vwap_qty (chia theo KL kỳ vọng), pov_qty (tối đa participation × KL kỳ vọng mỗi khung,
    dồn sớm nhất có thể), pov_remaining (còn lại sau khung), vwap_rate (vwap_qty / KL kỳ vọng).
    """
    if not 0 < participation <= 1:
        raise ValueError("participation phải trong (0, 1]")
    h = horizon.copy()
    if h.empty:
        for c in ("vwap_qty", "pov_qty", "pov_remaining", "vwap_rate"):
            h[c] = pd.Series(dtype=float)
        return h
    ev = h["expected_volume"].to_numpy(dtype=float)
    h["vwap_qty"] = allocate_lots(total_qty, ev, lot)
    remaining, pov, rem = float(total_qty), [], []
    for v in ev:
        q = min(_round_lots(participation * v, lot), remaining)
        remaining -= q
        pov.append(q)
        rem.append(remaining)
    h["pov_qty"], h["pov_remaining"] = pov, rem
    h["vwap_rate"] = h["vwap_qty"] / h["expected_volume"].where(h["expected_volume"] > 0)
    return h.reset_index(drop=True)


def sessions_needed(total_qty: float, profile: pd.DataFrame, start_bin: str, participation: float,
                    first_bin_fraction: float = 1.0, today_scale: float = 1.0, max_sessions: int = 5) -> int:
    """Số phiên ít nhất (tính cả phiên hiện tại) để hoàn tất Q mà không vượt trần tham gia; tối đa max_sessions."""
    for n in range(1, max_sessions + 1):
        h = build_horizon(profile, start_bin, SESSION_END, n, first_bin_fraction, today_scale)
        cap = float((participation * h["expected_volume"]).sum()) if not h.empty else 0.0
        if cap >= total_qty:
            return n
    return max_sessions
