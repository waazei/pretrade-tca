"""Bộ chỉ số thanh khoản & chi phí cho một mã — đầu vào cho giao diện và xếp hạng."""
from __future__ import annotations

from dataclasses import dataclass, asdict

import numpy as np
import pandas as pd

from data.storage import Storage
from finance import impact, spread

from .spread_model import SpreadCalibration, choose_spread
from finance.book import levels_from_row, walk_the_book
from finance.volume_profile import intraday_volume_profile


@dataclass
class SymbolMetrics:
    symbol: str
    adv: float                 # KL bình quân 20 phiên
    adv_value: float           # giá trị bình quân 20 phiên (VND)
    sigma_daily: float
    last_price: float | None
    spread_bps: float          # spread thật (median các phiên có sổ lệnh) hoặc ước lượng đã hiệu chỉnh
    half_spread_bps: float
    spread_source: str         # 'quote' | 'est' | 'none'
    spread_label: str          # mô tả nguồn để hiển thị
    amihud_per_bn: float
    kyle_lambda_bps_per_bn: float
    kyle_t: float
    n_days_daily: int
    n_days_bars: int
    n_quote_days: int          # số phiên có sổ lệnh thật đủ dữ liệu
    n_trades: int

    def as_dict(self) -> dict:
        return asdict(self)


def _last_price(trades: pd.DataFrame, daily: pd.DataFrame) -> float | None:
    if not trades.empty and trades["last_price"].notna().any():
        return float(trades["last_price"].dropna().iloc[-1])
    if not daily.empty:
        return float(daily["close"].dropna().iloc[-1])
    return None


def compute_symbol_metrics(storage: Storage, symbol: str,
                           cal: SpreadCalibration | None = None) -> SymbolMetrics:
    daily = storage.load_daily(symbol, lookback_days=60)
    bars = storage.load_bars(symbol)
    t_day = storage.last_date("trades", symbol)   # chỉ nạp phiên gần nhất — nhanh khi rổ lớn
    trades = storage.load_trades(symbol, t_day, t_day) if t_day else pd.DataFrame()

    adv = impact.average_daily_volume(daily)
    adv_val = float(daily["value"].tail(20).mean()) if not daily.empty and "value" in daily else float("nan")
    sigma = impact.daily_volatility(daily)
    kyle = impact.kyle_lambda(bars)

    sc = choose_spread(storage, symbol, cal or SpreadCalibration(None, {"tất cả": 0.0}, 0), adv_val)
    sp = sc.spread_bps

    return SymbolMetrics(
        symbol=symbol, adv=adv, adv_value=adv_val, sigma_daily=sigma,
        last_price=_last_price(trades, daily), spread_bps=sp,
        half_spread_bps=sp / 2 if not np.isnan(sp) else float("nan"),
        spread_source=sc.source, spread_label=sc.label,
        amihud_per_bn=impact.amihud_illiquidity(daily),
        kyle_lambda_bps_per_bn=kyle.lam_bps_per_bn, kyle_t=kyle.t_stat,
        n_days_daily=len(daily), n_days_bars=bars["trading_date"].nunique() if not bars.empty else 0,
        n_quote_days=sc.n_days if sc.source == "quote" else 0, n_trades=len(trades),
    )


def latest_book_cost(storage: Storage, symbol: str, side: str, qty: float,
                     quote: pd.DataFrame | None = None) -> dict | None:
    """Chi phí nếu ăn sổ lệnh NGAY theo quote gần nhất, hoặc theo `quote` truyền vào (None nếu chưa có quote)."""
    q = spread.add_spread_columns(storage.load_latest_quote(symbol) if quote is None else quote)
    if q.empty:
        return None
    row = q.iloc[-1]
    levels = levels_from_row(row, side)
    res = walk_the_book(levels, qty, mid=float(row["mid"]), side=side)
    return {"ts": row["ts"], "mid": float(row["mid"]), "levels": levels, "result": res}


def profile_for(storage: Storage, symbol: str) -> pd.DataFrame:
    bars = storage.load_bars(symbol)
    prof = intraday_volume_profile(bars)
    if prof.empty:
        # Dự phòng: hồ sơ từ dữ liệu khớp lệnh streaming (nếu có nhiều phiên)
        tr = storage.load_trades(symbol)
        if not tr.empty:
            tr = tr.rename(columns={"last_vol": "volume"})
            prof = intraday_volume_profile(tr[["ts", "trading_date", "volume"]])
    return prof
