"""Mô phỏng thực thi lịch chia lệnh trên dữ liệu thị trường ĐÃ GHI (không phát sinh lệnh thật).

Giả định (ghi rõ trong báo cáo):
- Trong mỗi bin, lệnh con được khớp ở VWAP của bin (ta giao dịch "theo nhịp" thị trường),
  cộng thêm `taker_cost_bps` nếu muốn tính chi phí lấy thanh khoản (mặc định 0 = không cộng).
  Kiểm chứng trong analytics/evaluation.py dùng 0 cho cả lịch rải lẫn lệnh dồn, vì nửa spread cộng như nhau
  cho hai cách và mục tiêu chỉ là đo độ bám VWAP ngày, không phải tổng chi phí.
- Khối lượng khớp trong bin không vượt `max_participation` × khối lượng thị trường của bin;
  phần chưa khớp được dồn sang bin sau; hết cửa sổ còn dư → unfilled.
- Không mô hình hóa tác động lâu dài của chính lệnh lên giá (đã nằm trong mô hình căn bậc hai
  ở lớp ước lượng); mô phỏng này đo "trượt giá so với arrival & so với VWAP ngày" trên dữ liệu thật.

Thước đo:
- slippage_vs_arrival_bps = sign × (avg_fill − arrival) / arrival × 10⁴  (sign = +1 mua, −1 bán)
- slippage_vs_vwap_bps    = sign × (avg_fill − VWAP_ngày) / VWAP_ngày × 10⁴
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .volume_profile import assign_bin

BPS = 10_000.0


@dataclass
class SimResult:
    side: str
    planned_qty: float
    filled_qty: float
    avg_fill_price: float | None
    arrival_price: float | None
    day_vwap: float | None
    slippage_vs_arrival_bps: float | None
    slippage_vs_vwap_bps: float | None
    fills: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def fill_ratio(self) -> float:
        return self.filled_qty / self.planned_qty if self.planned_qty else 0.0


def _bin_market(trades_or_bars: pd.DataFrame, bin_minutes: int) -> pd.DataFrame:
    """Gom dữ liệu thị trường theo bin: [bin, volume, vwap, first_price]."""
    df = trades_or_bars.copy()
    if "last_vol" in df.columns:  # dữ liệu khớp lệnh (streaming)
        df = df.dropna(subset=["last_price", "last_vol"])
        df = df[df["last_vol"] > 0]
        df["vol"], df["px"] = df["last_vol"], df["last_price"]
        df["val"] = df["vol"] * df["px"]
    else:  # nến 1 phút
        df = df.dropna(subset=["close", "volume"])
        df["vol"] = df["volume"]
        df["val"] = df["value"].where(df["value"].notna() & (df["value"] > 0), df["volume"] * df["close"])
        df["px"] = df["close"]
    df["bin"] = assign_bin(df["ts"], bin_minutes)
    df = df.dropna(subset=["bin"]).sort_values("ts")
    g = df.groupby("bin")
    out = pd.DataFrame({
        "volume": g["vol"].sum(),
        "value": g["val"].sum(),
        "first_price": g["px"].first(),
    })
    out["vwap"] = out["value"] / out["volume"].replace(0, np.nan)
    return out.reset_index()


def simulate_execution(schedule: pd.DataFrame, market_day: pd.DataFrame, side: str,
                       max_participation: float = 0.25, taker_cost_bps: float = 0.0,
                       bin_minutes: int = 15) -> SimResult:
    side = side.lower()
    sign = 1.0 if side == "buy" else -1.0
    planned = float(schedule["qty"].sum()) if not schedule.empty else 0.0
    if planned <= 0 or market_day.empty:
        return SimResult(side, planned, 0.0, None, None, None, None, None)

    mkt = _bin_market(market_day, bin_minutes).set_index("bin")
    # VWAP ngày từ dữ liệu khớp (độc lập với AvgPrice API — dùng để đối chiếu trong kiểm thử)
    day_vwap = float(mkt["value"].sum() / mkt["volume"].sum()) if mkt["volume"].sum() > 0 else None

    rows, carry, cost, filled = [], 0.0, 0.0, 0.0
    arrival = None
    for _, s in schedule.iterrows():
        b = s["bin"]
        want = float(s["qty"]) + carry
        if b not in mkt.index or not (mkt.loc[b, "volume"] > 0):
            carry = want
            rows.append({"bin": b, "planned": s["qty"], "filled": 0.0, "price": np.nan,
                         "market_volume": 0.0, "note": "không có dữ liệu"})
            continue
        if arrival is None:
            arrival = float(mkt.loc[b, "first_price"])
        cap = max_participation * float(mkt.loc[b, "volume"])
        fill = min(want, cap)
        px = float(mkt.loc[b, "vwap"]) * (1 + sign * taker_cost_bps / BPS)
        cost += fill * px
        filled += fill
        carry = want - fill
        rows.append({"bin": b, "planned": s["qty"], "filled": fill, "price": px,
                     "market_volume": float(mkt.loc[b, "volume"]),
                     "note": "" if carry == 0 else f"dồn {carry:,.0f}"})
    fills = pd.DataFrame(rows)
    avg = cost / filled if filled > 0 else None
    s_arr = sign * (avg - arrival) / arrival * BPS if (avg and arrival) else None
    s_vwap = sign * (avg - day_vwap) / day_vwap * BPS if (avg and day_vwap) else None
    return SimResult(side, planned, filled, avg, arrival, day_vwap, s_arr, s_vwap, fills)


def immediate_execution_vs_scheduled(schedule: pd.DataFrame, market_day: pd.DataFrame, side: str,
                                     **kw) -> dict:
    """So sánh: thực thi toàn bộ ở bin đầu (dồn lệnh) vs rải theo lịch — để minh họa giá trị chia lệnh."""
    sched = simulate_execution(schedule, market_day, side, **kw)
    lump = schedule.copy()
    lump["qty"] = 0.0
    lump.loc[lump.index[0], "qty"] = float(schedule["qty"].sum())
    lumped = simulate_execution(lump, market_day, side, **kw)
    return {"scheduled": sched, "lumped": lumped}
