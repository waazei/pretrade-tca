"""Ước lượng spread KHÔNG cần sổ lệnh — chỉ từ nến (dùng khi chưa có/không đủ dữ liệu X-QUOTE).

1. Sàn bước giá: spread niêm yết không thể nhỏ hơn 1 bước giá →  tick / giá × 10⁴ (bps).
   Bước giá cổ phiếu: HOSE <10.000đ: 10đ · 10.000–49.950đ: 50đ · ≥50.000đ: 100đ; HNX/UPCOM: 100đ.
2. Abdi & Ranaldo (2017), "CHL":  s² = 4 · E[(c_t − η_t)(c_t − η_{t+1})]
   với c = log giá đóng, η = (log H + log L)/2 (điểm giữa biên độ). Âm → 0.
3. Corwin & Schultz (2012), "high–low": dùng biên độ 1 nến và 2 nến liên tiếp
   β = ln(H_t/L_t)² + ln(H_{t+1}/L_{t+1})²,  γ = ln(max H / min L)²,  k = 3 − 2√2
   α = (√(2β) − √β)/k − √(γ/k),  S = 2(e^α − 1)/(1 + e^α). Âm → 0.

Chỉ dùng nến khớp lệnh liên tục; bỏ nến ATO/ATC vì giá khớp theo phiên định kỳ không phản ánh spread.
Khung liên tục theo sàn: HOSE 09:15–11:29 (09:00–09:15 là ATO), HNX/UPCOM 09:00–11:29 (không có ATO);
chiều 13:00–14:29 cho cả hai (14:30–14:45 ATC; HNX có thêm PLO 14:45–15:00, không phải khớp liên tục). Cặp nến không nối qua nghỉ trưa hay qua ngày.
Ước lượng cuối = max(sàn bước giá, Abdi–Ranaldo); Corwin–Schultz giữ để so sánh khi kiểm chứng.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

BPS = 10_000.0
_K = 3 - 2 * np.sqrt(2)


def tick_size(price: float, board: str = "HOSE") -> float:
    board = (board or "HOSE").upper()
    if "HNX" in board or "UPCOM" in board:
        return 100.0
    if price < 10_000:
        return 10.0
    if price < 50_000:
        return 50.0
    return 100.0


def tick_spread_bps(price: float, board: str = "HOSE") -> float:
    """Spread tối thiểu (1 bước giá) theo bps của giá tham chiếu."""
    if not price or price <= 0:
        return float("nan")
    return tick_size(price, board) / price * BPS


def continuous_open_minute(board: str = "HOSE") -> int:
    """Phút bắt đầu khớp lệnh liên tục buổi sáng: HOSE 09:15 (sau ATO), HNX/UPCOM 09:00."""
    b = (board or "HOSE").upper()
    return 9 * 60 if ("HNX" in b or "UPCOM" in b) else 9 * 60 + 15


def continuous_mask(ts: pd.Series, board: str = "HOSE") -> pd.Series:
    """True cho thời điểm thuộc khớp lệnh liên tục của sàn: sáng từ continuous_open_minute(board) tới 11:29,
    chiều 13:00–14:29."""
    m = ts.dt.hour * 60 + ts.dt.minute
    return ((m >= continuous_open_minute(board)) & (m < 11 * 60 + 30)) | ((m >= 13 * 60) & (m < 14 * 60 + 30))


def _pairs(bars: pd.DataFrame) -> pd.DataFrame:
    """Ghép nến t với nến t+1 cùng ngày, cùng buổi (sáng/chiều)."""
    b = bars.sort_values("ts").copy()
    b["half"] = np.where(b["ts"].dt.hour < 12, "am", "pm")
    nxt = b.groupby(["trading_date", "half"]).shift(-1)
    b["h1"], b["l1"] = nxt["high"], nxt["low"]
    return b.dropna(subset=["h1", "l1"])


def abdi_ranaldo_bps(bars: pd.DataFrame) -> float:
    b = _pairs(bars)
    if len(b) < 20:
        return float("nan")
    c = np.log(b["close"])
    eta0 = (np.log(b["high"]) + np.log(b["low"])) / 2
    eta1 = (np.log(b["h1"]) + np.log(b["l1"])) / 2
    s2 = 4 * np.mean((c - eta0) * (c - eta1))
    return float(np.sqrt(max(s2, 0.0)) * BPS)


def corwin_schultz_bps(bars: pd.DataFrame) -> float:
    b = _pairs(bars)
    if len(b) < 20:
        return float("nan")
    beta = np.log(b["high"] / b["low"]) ** 2 + np.log(b["h1"] / b["l1"]) ** 2
    gamma = np.log(np.maximum(b["high"], b["h1"]) / np.minimum(b["low"], b["l1"])) ** 2
    alpha = (np.sqrt(2 * beta) - np.sqrt(beta)) / _K - np.sqrt(gamma / _K)
    s = 2 * (np.exp(alpha) - 1) / (1 + np.exp(alpha))
    return float(np.clip(s, 0, None).mean() * BPS)


def daily_spread_estimates(bars: pd.DataFrame, board: str = "HOSE") -> pd.DataFrame:
    """Mỗi ngày: [trading_date, n_bars, price, tick_bps, ar_bps, cs_bps, est_bps]."""
    cols = ["trading_date", "n_bars", "price", "tick_bps", "ar_bps", "cs_bps", "est_bps"]
    if bars is None or bars.empty:
        return pd.DataFrame(columns=cols)
    b = bars.dropna(subset=["high", "low", "close"])
    b = b[(b["low"] > 0) & (b["high"] >= b["low"])]
    b = b[continuous_mask(b["ts"], board)]
    rows = []
    for d, g in b.groupby("trading_date"):
        price = float(g["close"].median())
        tick = tick_spread_bps(price, board)
        ar = abdi_ranaldo_bps(g)
        rows.append({"trading_date": d, "n_bars": len(g), "price": price, "tick_bps": tick,
                     "ar_bps": ar, "cs_bps": corwin_schultz_bps(g),
                     "est_bps": float(np.nanmax([tick, ar])) if not np.isnan(tick) else ar})
    return pd.DataFrame(rows, columns=cols)
