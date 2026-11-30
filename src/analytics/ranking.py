"""Xếp hạng rổ mã theo chi phí thực thi cho một giá trị lệnh, và bản đồ nhiệt spread."""
from __future__ import annotations

import numpy as np
import pandas as pd

from data.storage import Storage
from finance import spread as sp
from finance.impact import DEFAULT_K, estimate_cost, liquidity_tier
from finance.schedule import round_order_qty
from finance.volume_profile import assign_bin

from .metrics import compute_symbol_metrics
from .spread_model import SpreadCalibration


def cost_to_trade_table(storage: Storage, symbols: list[str], order_value_vnd: float,
                        k: float = DEFAULT_K, cal: SpreadCalibration | None = None) -> pd.DataFrame:
    rows = []
    for s in symbols:
        try:
            m = compute_symbol_metrics(storage, s, cal)
        except Exception as exc:  # noqa: BLE001
            rows.append({"symbol": s, "error": str(exc)})
            continue
        if not m.last_price or np.isnan(m.adv):
            rows.append({"symbol": s, "error": "thiếu dữ liệu ngày/giá"})
            continue
        qty = round_order_qty(order_value_vnd / m.last_price)   # cùng quy tắc lô 100 như màn hình chính
        est = estimate_cost(qty, m.adv, m.sigma_daily, m.half_spread_bps, k)
        rows.append({
            "symbol": s, "last_price": m.last_price, "qty": qty,
            "adv": m.adv, "adv_value_bn": m.adv_value / 1e9, "sigma_daily_pct": m.sigma_daily * 100,
            "spread_bps": m.spread_bps, "spread_source": m.spread_label, "q_over_adv_pct": est.participation_of_adv * 100,
            "half_spread_bps": est.half_spread_bps, "impact_bps": est.impact_bps,
            "total_cost_bps": est.total_bps, "cost_vnd": est.total_value_cost(m.last_price),
            "tier": liquidity_tier(est.participation_of_adv),
            "amihud_per_bn": m.amihud_per_bn, "kyle_bps_per_bn": m.kyle_lambda_bps_per_bn,
        })
    df = pd.DataFrame(rows)
    if "total_cost_bps" in df.columns:
        df = df.sort_values("total_cost_bps", na_position="last")
    return df.reset_index(drop=True)


def spread_heatmap(storage: Storage, symbol: str, bin_minutes: int = 15) -> pd.DataFrame:
    """Pivot ngày × bin: median spread (bps). Dùng để vẽ bản đồ nhiệt thanh khoản trong ngày."""
    q = sp.add_spread_columns(storage.load_quotes(symbol))
    if q.empty:
        return pd.DataFrame()
    q["bin"] = assign_bin(q["ts"], bin_minutes)
    q = q.dropna(subset=["bin"])
    return q.pivot_table(index="trading_date", columns="bin", values="spread_bps", aggfunc="median")


def depth_heatmap(storage: Storage, symbol: str, bin_minutes: int = 15, levels: int = 3) -> pd.DataFrame:
    """Pivot ngày × bin: median tổng KL hiện có ở `levels` mức đầu hai bên (độ sâu nhìn thấy)."""
    q = storage.load_quotes(symbol)
    if q.empty:
        return pd.DataFrame()
    cols = [f"bid_vol{i}" for i in range(1, levels + 1)] + [f"ask_vol{i}" for i in range(1, levels + 1)]
    q["depth"] = q[cols].fillna(0).sum(axis=1)
    q["bin"] = assign_bin(q["ts"], bin_minutes)
    q = q.dropna(subset=["bin"])
    return q.pivot_table(index="trading_date", columns="bin", values="depth", aggfunc="median")
