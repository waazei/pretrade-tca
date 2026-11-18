"""Walk-the-book: chi phí nếu thực thi NGAY một khối lượng Q bằng cách ăn dần các mức giá.

- Mua: ăn Ask1 → Ask2 → … ; Bán: ăn Bid1 → Bid2 → …
- cost_bps = (giá khớp bình quân − mid) / mid × 10⁴  (dương = tốn phí, cho cả hai chiều)
- Nếu độ sâu hiện có không đủ, phần dư được báo là `unfilled` (HOSE chỉ lộ 3 mức).
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

BPS = 10_000.0
Level = tuple[float, float]  # (price, volume)


@dataclass
class WalkResult:
    filled_qty: float
    unfilled_qty: float
    avg_price: float | None
    cost_bps: float | None      # so với mid
    levels_used: int
    visible_depth: float        # tổng KL hiện có ở các mức

    @property
    def fill_ratio(self) -> float:
        total = self.filled_qty + self.unfilled_qty
        return self.filled_qty / total if total > 0 else 0.0


def levels_from_row(row: pd.Series | dict, side: str, depth: int = 10) -> list[Level]:
    """Lấy các mức (giá, KL) từ một dòng quotes; bỏ mức trống. side ∈ {'buy','sell'}."""
    side = side.lower()
    px_key, vol_key = ("ask_px", "ask_vol") if side == "buy" else ("bid_px", "bid_vol")
    get = row.get if isinstance(row, dict) else (lambda k: row[k] if k in row.index else None)
    out: list[Level] = []
    for i in range(1, depth + 1):
        p, v = get(f"{px_key}{i}"), get(f"{vol_key}{i}")
        if p is None or v is None or pd.isna(p) or pd.isna(v) or p <= 0 or v <= 0:
            continue
        out.append((float(p), float(v)))
    # Mua: giá tăng dần; Bán: giá giảm dần (đảm bảo thứ tự dù dữ liệu xáo)
    out.sort(key=lambda x: x[0], reverse=(side == "sell"))
    return out


def walk_the_book(levels: list[Level], qty: float, mid: float | None = None, side: str = "buy") -> WalkResult:
    if qty <= 0:
        raise ValueError("qty phải > 0")
    if mid is None:
        mid = levels[0][0] if levels else None
    remaining, cost, used = qty, 0.0, 0
    for price, vol in levels:
        if remaining <= 0:
            break
        take = min(vol, remaining)
        cost += take * price
        remaining -= take
        used += 1
    filled = qty - remaining
    avg = cost / filled if filled > 0 else None
    cost_bps = None
    if avg is not None and mid:
        signed = (avg - mid) if side.lower() == "buy" else (mid - avg)
        cost_bps = signed / mid * BPS
    return WalkResult(
        filled_qty=filled, unfilled_qty=remaining, avg_price=avg, cost_bps=cost_bps,
        levels_used=used, visible_depth=sum(v for _, v in levels),
    )


def visible_depth_value(levels: list[Level]) -> float:
    """Giá trị (VND) thanh khoản nhìn thấy ở các mức."""
    return float(sum(p * v for p, v in levels))
