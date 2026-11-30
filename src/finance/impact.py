"""Tác động thị trường & thanh khoản.

1. Amihud (2002) illiquidity:   ILLIQ = mean( |r_t| / Value_t )   (×10⁹ → "% biến động trên 1 tỷ VND")
2. Kyle (1985) λ:               Δp_t/p_{t-1} (bps) = α + λ·SignedVolume_t + ε, trên nến 1 phút
                               (dấu khối lượng theo quy tắc tick: sign(close − open), fallback sign(close − close_{t−1}))
3. Luật căn bậc hai (Almgren et al. 2005; Gatheral 2010):
                               Impact_bps = k · σ_daily · sqrt(Q / ADV) · 10⁴
   σ_daily: độ lệch chuẩn lợi suất ngày (20 phiên), ADV: khối lượng bình quân ngày (20 phiên),
   k: hệ số hiệu chỉnh — mặc định 0.6 (vùng 0.3–1.0 trong tài liệu), được ước lượng lại từ dữ liệu
   tự thu (xem analytics/calibration.py).

4. Tổng chi phí kỳ vọng (pre-trade): Cost_bps = half_spread_bps + Impact_bps
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

BPS = 10_000.0
DEFAULT_K = 0.6


# ------------------------------------------------------------------ Amihud
def amihud_illiquidity(daily: pd.DataFrame, per_value: float = 1e9) -> float:
    """ILLIQ trên mỗi `per_value` VND giá trị giao dịch (mặc định 1 tỷ). NaN nếu < 5 ngày."""
    if daily is None or len(daily) < 5:
        return float("nan")
    d = daily.dropna(subset=["close", "value"]).copy()
    d = d[d["value"] > 0]
    if len(d) < 5:
        return float("nan")
    r = d["close"].pct_change().abs()
    return float((r / d["value"]).mean() * per_value)


# ------------------------------------------------------------------ Kyle λ
@dataclass
class KyleResult:
    lam_bps_per_bn: float   # bps dịch chuyển giá trên mỗi 1 tỷ VND dòng lệnh có dấu
    t_stat: float
    r2: float
    n: int


def signed_volume(bars: pd.DataFrame) -> pd.Series:
    """Khối lượng có dấu theo quy tắc tick trên nến: +vol nếu close>open, −vol nếu ngược lại,
    nếu close==open dùng dấu so với close trước; 0 nếu vẫn không xác định."""
    sign = np.sign(bars["close"] - bars["open"])
    prev = np.sign(bars["close"] - bars["close"].shift(1))
    sign = sign.where(sign != 0, prev).fillna(0)
    return sign * bars["volume"]


def kyle_lambda(bars: pd.DataFrame, min_obs: int = 60) -> KyleResult:
    """Hồi quy OLS Δp/p (bps) lên dòng lệnh có dấu (tỷ VND) trên nến 1 phút cùng một mã."""
    b = bars.dropna(subset=["open", "close", "volume"]).copy()
    b = b[b["volume"] >= 0]
    if len(b) < min_obs:
        return KyleResult(float("nan"), float("nan"), float("nan"), len(b))
    b = b.sort_values("ts")
    # Không nối lợi suất qua ngày/nghỉ trưa: tính Δp trong cùng ngày
    b["ret_bps"] = b.groupby("trading_date")["close"].pct_change() * BPS
    b["sflow_bn"] = signed_volume(b) * b["close"] / 1e9  # giá trị có dấu (tỷ VND)
    b = b.dropna(subset=["ret_bps", "sflow_bn"])
    if len(b) < min_obs:
        return KyleResult(float("nan"), float("nan"), float("nan"), len(b))
    x, y = b["sflow_bn"].to_numpy(), b["ret_bps"].to_numpy()
    # Dòng lệnh không biến thiên (vd. mã nằm trần/sàn cả kỳ: mọi nến close = open → dấu 0) → λ không xác định.
    # Trả NaN thay vì để np.linalg.inv ném LinAlgError làm hỏng chỉ số của cả mã.
    if not np.isfinite(x).all() or np.ptp(x) == 0:
        return KyleResult(float("nan"), float("nan"), float("nan"), len(b))
    X = np.column_stack([np.ones_like(x), x])
    beta, res, *_ = np.linalg.lstsq(X, y, rcond=None)
    yhat = X @ beta
    resid = y - yhat
    n, k = len(y), 2
    sigma2 = (resid @ resid) / max(n - k, 1)
    cov = sigma2 * np.linalg.pinv(X.T @ X)   # pinv: an toàn cả khi X gần suy biến
    se = float(np.sqrt(cov[1, 1])) if cov[1, 1] > 0 else float("nan")
    sst = float(((y - y.mean()) ** 2).sum())
    r2 = 1 - float(resid @ resid) / sst if sst > 0 else float("nan")
    return KyleResult(float(beta[1]), float(beta[1] / se) if se and se > 0 else float("nan"), r2, n)


# ------------------------------------------------------------------ Sqrt law
def daily_volatility(daily: pd.DataFrame, window: int = 20) -> float:
    d = daily.dropna(subset=["close"]).tail(window + 1)
    if len(d) < 6:
        return float("nan")
    return float(np.log(d["close"]).diff().dropna().std(ddof=1))


def average_daily_volume(daily: pd.DataFrame, window: int = 20) -> float:
    d = daily.dropna(subset=["volume"]).tail(window)
    return float(d["volume"].mean()) if len(d) else float("nan")


def sqrt_impact_bps(sigma_daily: float, qty: float, adv: float, k: float = DEFAULT_K) -> float:
    if qty <= 0:
        return 0.0
    if not (adv and adv > 0) or sigma_daily is None or np.isnan(sigma_daily):
        return float("nan")
    return float(k * sigma_daily * np.sqrt(qty / adv) * BPS)


@dataclass
class CostEstimate:
    qty: float
    adv: float
    sigma_daily: float
    participation_of_adv: float   # Q / ADV
    half_spread_bps: float
    impact_bps: float
    total_bps: float
    k: float

    def total_value_cost(self, price: float) -> float:
        """Chi phí tuyệt đối (VND) ≈ total_bps × giá trị lệnh."""
        return self.total_bps / BPS * self.qty * price


def estimate_cost(qty: float, adv: float, sigma_daily: float, half_spread: float,
                  k: float = DEFAULT_K) -> CostEstimate:
    imp = sqrt_impact_bps(sigma_daily, qty, adv, k)
    hs = half_spread if half_spread is not None else float("nan")
    return CostEstimate(
        qty=qty, adv=adv, sigma_daily=sigma_daily,
        participation_of_adv=(qty / adv) if adv else float("nan"),
        half_spread_bps=hs, impact_bps=imp, total_bps=hs + imp, k=k,
    )


def liquidity_tier(q_over_adv: float) -> str:
    """Phân hạng theo tỷ lệ Q/ADV — ngưỡng theo thông lệ thực thi (Kissell 2013):
    < 1%: không đáng kể; 1–5%: vừa, có thể vào trong phiên; 5–20%: lớn, nên chia nhiều phiên;
    > 20%: rất lớn, cân nhắc giao dịch thỏa thuận."""
    if np.isnan(q_over_adv):
        return "không xác định"
    if q_over_adv < 0.01:
        return "nhỏ (<1% ADV)"
    if q_over_adv < 0.05:
        return "vừa (1–5% ADV)"
    if q_over_adv < 0.20:
        return "lớn (5–20% ADV)"
    return "rất lớn (>20% ADV)"


# ---------------------------------------------------------------- % tham gia tối ưu (đánh đổi tác động – rủi ro thời gian)
# Thực hiện Q với tỷ lệ tham gia ρ (lệnh / khối lượng thị trường) mất T = (Q/ADV)/ρ phiên.
#   Tác động   = k·σ·√(Q / KL thị trường trong lúc thực hiện) = k·σ·√ρ   (trùng công thức trên khi T = 1 phiên)
#   Rủi ro     = σ·√(T/3): độ lệch chuẩn chi phí do giá trôi khi còn giữ phần lệnh chưa khớp, giảm tuyến tính
#                (Almgren & Chriss, 2000)
# Mục tiêu: min  k·σ·√ρ + λ·σ·√(q/(3ρ)),  q = Q/ADV  ⇒  ρ* = λ·√(q/3) / k   (σ triệt tiêu).
# λ là mức ngại rủi ro: λ = 1 cân bằng kỳ vọng với một độ lệch chuẩn; λ = 2 ưu tiên xong nhanh.
RISK_AVERSION = {"Cân bằng": 1.0, "Cần xong nhanh": 2.0}
RHO_MIN, RHO_MAX = 0.05, 0.50


def optimal_participation(q_over_adv: float, k: float = DEFAULT_K, risk_aversion: float = 1.0,
                          lo: float = RHO_MIN, hi: float = RHO_MAX) -> float:
    """ρ* = λ·√(q/3)/k, chặn trong [lo, hi] và làm tròn tới 1%."""
    if not (q_over_adv and q_over_adv > 0 and k and k > 0) or np.isnan(q_over_adv):
        return float("nan")
    rho = risk_aversion * np.sqrt(q_over_adv / 3.0) / k
    return float(np.round(np.clip(rho, lo, hi), 2))


def participation_tradeoff(q_over_adv: float, sigma_daily: float, k: float = DEFAULT_K, risk_aversion: float = 1.0,
                           rhos: np.ndarray | None = None) -> pd.DataFrame:
    """Bảng [rho, impact_bps, risk_bps, objective_bps, sessions] để vẽ đường đánh đổi."""
    rhos = np.linspace(0.02, 0.6, 59) if rhos is None else np.asarray(rhos, dtype=float)
    imp = k * sigma_daily * np.sqrt(rhos) * BPS
    risk = sigma_daily * np.sqrt(q_over_adv / (3.0 * rhos)) * BPS
    return pd.DataFrame({"rho": rhos, "impact_bps": imp, "risk_bps": risk,
                         "objective_bps": imp + risk_aversion * risk, "sessions": q_over_adv / rhos})
