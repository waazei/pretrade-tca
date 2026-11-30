"""Chế độ realtime: kết hợp dữ liệu lịch sử đã thu với dữ liệu của phiên đang diễn ra tại thời điểm phân tích.

Nguồn dữ liệu phiên hiện tại: nến 1 phút qua REST của SSI FastConnect (không cần OTP), lấy tới đúng thời điểm
phân tích. Ở chế độ "xem như lúc", có thể phát lại một phiên đã lưu trong cơ sở dữ liệu, hoặc một phiên bất kỳ
qua REST; khi đó mọi số liệu lịch sử chỉ dùng các phiên TRƯỚC phiên đó (không nhìn trước tương lai).

Ba điều chỉnh, mỗi điều chỉnh là một tỷ số "hôm nay / bình thường", co về 1 khi dữ liệu hôm nay còn ít:
1. Thanh khoản: KL đã khớp tới giờ / (ADV × tỷ trọng KL thường thấy tới cùng giờ).
2. Biến động: độ lệch chuẩn lợi suất 1 phút hôm nay / trung vị của các phiên lịch sử.
3. Spread: spread ước lượng từ nến hôm nay / trung vị spread ước lượng các phiên lịch sử,
   nhân vào spread nền (spread thật từ sổ lệnh nếu có, nếu không là ước lượng đã hiệu chỉnh).
Co về 1 theo hình học: tỷ số_dùng = tỷ số_thô ^ w, với w ∈ [0, 1] tăng theo lượng dữ liệu hôm nay.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd

from finance import impact
from finance.spread_estimators import continuous_mask, daily_spread_estimates, tick_spread_bps
from finance.volume_profile import AFTERNOON, MORNING, assign_bin, intraday_volume_profile

from .spread_model import EST_LOOKBACK_DAYS, MIN_QUOTES_PER_DAY, SpreadCalibration

BIN_MINUTES = 15
FULL_WEIGHT_SHARE = 0.30      # đã qua ≥30% khối lượng thường thấy của phiên → tin hoàn toàn số liệu hôm nay
FULL_WEIGHT_RETURNS = 120     # ≥120 lợi suất 1 phút → tin hoàn toàn biến động hôm nay
FULL_WEIGHT_BARS = 60         # ≥60 nến khớp lệnh liên tục → tin hoàn toàn spread hôm nay
CLIP_VOLUME = (0.25, 4.0)
CLIP_RATIO = (0.5, 3.0)
TODAY_GRACE_MIN = 9 * 60 + 30   # trước 9:30 mà hôm nay chưa có nến: coi là phiên chưa khớp (ATO), không phải ngày nghỉ


@dataclass
class LiveSnapshot:
    symbol: str
    session_date: str            # phiên dùng để lấy dữ liệu hôm nay
    as_of: str                   # thời điểm phân tích (ISO, giờ VN)
    source: str                  # "ssi" (REST) | "db" (phiên đã lưu)
    phase: str                   # "pre" (trước giờ mở cửa) | "open" | "lunch" | "closed" (đã đóng cửa)
    last_bar: str | None         # nến 1 phút cuối cùng đã dùng
    n_bars: int
    last_price: float
    ref_price: float             # giá đóng cửa phiên trước
    adv: float                   # KL bình quân 20 phiên trước phiên này
    adv_value: float
    sigma_daily: float           # σ ngày lịch sử
    vol_so_far: float            # KL đã khớp trong phiên tới thời điểm phân tích
    expected_share: float        # tỷ trọng KL thường thấy tới cùng giờ
    volume_ratio_raw: float      # KL hôm nay / bình thường tới cùng giờ
    volume_ratio: float          # sau khi co về 1
    sigma_ratio: float           # biến động hôm nay / bình thường (đã co)
    sigma_live: float
    spread_base_bps: float       # spread nền từ dữ liệu lịch sử
    spread_base_label: str
    spread_ratio: float          # spread ước lượng hôm nay / bình thường (đã co)
    spread_live_bps: float
    start_bin: str               # khung 15 phút đầu tiên còn thực hiện được
    start_fraction: float        # phần thời gian còn lại của khung đó
    next_session: bool           # True: cửa sổ bắt đầu từ phiên kế tiếp (phiên này đã đóng cửa)
    profile: pd.DataFrame        # hồ sơ KL lịch sử (trước phiên này)

    def as_dict(self) -> dict:
        d = asdict(self)
        d.pop("profile")
        return d

    @property
    def half_spread_bps(self) -> float:
        return self.spread_live_bps / 2 if np.isfinite(self.spread_live_bps) else float("nan")

    @property
    def adv_live(self) -> float:
        """ADV dùng cho tác động thị trường: ADV lịch sử × thanh khoản hôm nay so với bình thường."""
        return self.adv * self.volume_ratio if np.isfinite(self.volume_ratio) else self.adv


# ------------------------------------------------------------------ thời điểm trong phiên
def _minutes(t: datetime | pd.Timestamp) -> int:
    return t.hour * 60 + t.minute


def session_position(as_of: pd.Timestamp) -> tuple[str, str, float]:
    """(phase, start_bin, start_fraction) tại thời điểm as_of trong ngày giao dịch."""
    m = _minutes(as_of) + as_of.second / 60
    mo_s, mo_e = MORNING[0].hour * 60 + MORNING[0].minute, MORNING[1].hour * 60 + MORNING[1].minute
    af_s, af_e = AFTERNOON[0].hour * 60 + AFTERNOON[0].minute, AFTERNOON[1].hour * 60 + AFTERNOON[1].minute
    if m < mo_s:
        return "pre", f"{mo_s // 60:02d}:{mo_s % 60:02d}", 1.0
    if mo_e <= m < af_s:
        return "lunch", f"{af_s // 60:02d}:{af_s % 60:02d}", 1.0
    if m >= af_e:
        return "closed", f"{mo_s // 60:02d}:{mo_s % 60:02d}", 1.0
    b = int(m // BIN_MINUTES) * BIN_MINUTES
    frac = 1.0 - (m - b) / BIN_MINUTES
    return "open", f"{b // 60:02d}:{b % 60:02d}", float(frac)


def expected_share_by(profile: pd.DataFrame, as_of: pd.Timestamp) -> float:
    """Tỷ trọng KL của một phiên bình thường đã khớp tới thời điểm as_of (nội suy trong khung hiện tại)."""
    if profile is None or profile.empty:
        return float("nan")
    phase, start_bin, frac = session_position(as_of)
    if phase == "pre":
        return 0.0
    if phase == "closed":
        return 1.0
    done = profile.loc[profile["bin"] < start_bin, "share"].sum()
    if phase == "open":
        cur = profile.loc[profile["bin"] == start_bin, "share"].sum()
        done += cur * (1.0 - frac)
    return float(done)


def _shrink(ratio: float, weight: float, clip: tuple[float, float]) -> float:
    if ratio is None or not np.isfinite(ratio) or ratio <= 0:
        return 1.0
    r = float(np.clip(ratio, *clip))
    w = float(np.clip(weight, 0.0, 1.0))
    return float(np.exp(w * np.log(r)))


def _minute_return_std(bars: pd.DataFrame) -> pd.Series:
    """Độ lệch chuẩn lợi suất log 1 phút theo từng ngày, không nối qua nghỉ trưa/qua đêm."""
    if bars is None or bars.empty:
        return pd.Series(dtype=float)
    b = bars.dropna(subset=["close"]).sort_values("ts").copy()
    b["half"] = np.where(b["ts"].dt.hour < 12, "am", "pm")
    b["r"] = np.log(b["close"]).groupby([b["trading_date"], b["half"]]).diff()
    g = b.dropna(subset=["r"]).groupby("trading_date")["r"]
    return g.std(ddof=1)[g.count() >= 30]


# ------------------------------------------------------------------ dữ liệu nền (chỉ trước phiên đang xét)
def base_spread_before(spread_daily: pd.DataFrame, cal: SpreadCalibration, adv_value: float,
                       before: str) -> tuple[float, str]:
    sd = spread_daily[spread_daily["trading_date"].astype(str) < before] if not spread_daily.empty else spread_daily
    real = sd[(sd["source"] == "quote") & (sd["n_obs"] >= MIN_QUOTES_PER_DAY)] if not sd.empty else sd
    if not real.empty:
        return float(real["spread_bps"].median()), f"sổ lệnh thật ({len(real)} phiên)"
    est = sd[sd["source"] == "est"].tail(EST_LOOKBACK_DAYS) if not sd.empty else sd
    if not est.empty and est["spread_bps"].notna().any():
        ticks = pd.to_numeric(est["tick_bps"], errors="coerce").dropna() if "tick_bps" in est else pd.Series(dtype=float)
        tick = float(ticks.median()) if len(ticks) else np.nan
        return cal.apply(float(est["spread_bps"].median()), adv_value, tick), f"ước lượng từ nến ({len(est)} phiên)"
    return float("nan"), "chưa có dữ liệu"


def build_snapshot(symbol: str, board: str, as_of: pd.Timestamp, session_bars: pd.DataFrame,
                   hist_bars: pd.DataFrame, hist_daily: pd.DataFrame, spread_daily: pd.DataFrame,
                   cal: SpreadCalibration, source: str, prev_close: float | None = None) -> LiveSnapshot:
    """Hàm thuần: ghép dữ liệu phiên đang xét (tới as_of) với lịch sử TRƯỚC phiên đó."""
    if session_bars is None or session_bars.empty:
        raise ValueError(f"{symbol}: không có nến 1 phút của phiên cần phân tích")
    d = str(session_bars["trading_date"].iloc[-1])
    sess = session_bars[session_bars["trading_date"].astype(str) == d]
    as_of_date = as_of.date().isoformat()
    if as_of_date == d:
        sess = sess[sess["ts"] < as_of.floor("min")]
        phase, start_bin, frac = session_position(as_of)
    elif as_of.weekday() < 5 and _minutes(as_of) < TODAY_GRACE_MIN:
        # Ngày giao dịch hôm nay nhưng chưa có nến (trước giờ mở cửa hoặc đang khớp định kỳ ATO, nến đầu tiên chỉ có
        # sau 9:15): phân tích cho phiên HÔM NAY, giá tham chiếu = giá đóng cửa phiên gần nhất, chưa điều chỉnh gì.
        if prev_close is None or not np.isfinite(prev_close) or str(session_bars["trading_date"].iloc[-1]) < as_of_date:
            prev_close = float(sess["close"].dropna().iloc[-1]) if not sess.empty else prev_close
        d, sess = as_of_date, sess.iloc[0:0]
        phase, start_bin, frac = session_position(as_of)
    else:                                     # cuối tuần, ngày nghỉ, hoặc sau giờ đóng cửa: phiên gần nhất đã đóng
        phase, start_bin, frac = "closed", "09:00", 1.0
    if sess.empty and phase not in ("pre", "open"):
        raise ValueError(f"{symbol}: chưa có nến nào trước {as_of:%H:%M %d/%m}")

    hb = hist_bars[hist_bars["trading_date"].astype(str) < d] if not hist_bars.empty else hist_bars
    hd = hist_daily[hist_daily["trading_date"].astype(str) < d] if not hist_daily.empty else hist_daily
    adv = impact.average_daily_volume(hd)
    adv_value = float(hd["value"].tail(20).mean()) if not hd.empty and "value" in hd else float("nan")
    sigma = impact.daily_volatility(hd)
    if prev_close is None or not np.isfinite(prev_close):
        prev_close = float(hd["close"].dropna().iloc[-1]) if not hd.empty else float("nan")
    profile = intraday_volume_profile(hb)

    # 1. thanh khoản hôm nay so với bình thường tới cùng giờ
    in_sess = sess.assign(bin=assign_bin(sess["ts"])).dropna(subset=["bin"]) if not sess.empty else sess
    vol_so_far = float(in_sess["volume"].fillna(0).sum()) if not in_sess.empty else 0.0
    exp_share = 1.0 if phase == "closed" else expected_share_by(profile, as_of)
    expected = adv * exp_share if np.isfinite(adv) and np.isfinite(exp_share) else float("nan")
    vol_raw = (vol_so_far / expected if not sess.empty and expected and np.isfinite(expected) and expected > 0
               else float("nan"))           # chưa có nến nào (ATO) → chưa so được thanh khoản
    w_vol = min(1.0, exp_share / FULL_WEIGHT_SHARE) if np.isfinite(exp_share) else 0.0
    vol_ratio = _shrink(vol_raw, w_vol, CLIP_VOLUME)

    # 2. biến động hôm nay so với bình thường
    hist_std = _minute_return_std(hb)
    today_std = _minute_return_std(sess) if len(sess) >= 31 else pd.Series(dtype=float)
    n_ret = max(len(sess) - 2, 0)
    s_raw = (float(today_std.iloc[-1]) / float(hist_std.median())
             if len(today_std) and len(hist_std) and hist_std.median() > 0 else float("nan"))
    sigma_ratio = _shrink(s_raw, n_ret / FULL_WEIGHT_RETURNS, CLIP_RATIO)
    sigma_live = sigma * sigma_ratio if np.isfinite(sigma) else float("nan")

    # 3. spread hôm nay so với bình thường, nhân vào spread nền
    base, base_label = base_spread_before(spread_daily, cal, adv_value, d)
    est_hist = daily_spread_estimates(hb, board)
    est_today = daily_spread_estimates(sess, board) if not sess.empty else pd.DataFrame()
    n_cont = int(continuous_mask(sess["ts"], board).sum()) if not sess.empty else 0
    sp_raw = (float(est_today["est_bps"].iloc[-1]) / float(est_hist["est_bps"].tail(EST_LOOKBACK_DAYS).median())
              if not est_today.empty and not est_hist.empty and est_hist["est_bps"].median() > 0 else float("nan"))
    spread_ratio = _shrink(sp_raw, n_cont / FULL_WEIGHT_BARS, CLIP_RATIO)
    last_price = float(sess["close"].dropna().iloc[-1]) if not sess.empty else prev_close
    tick = tick_spread_bps(last_price, board) if last_price and np.isfinite(last_price) else float("nan")
    spread_live = base * spread_ratio if np.isfinite(base) else float("nan")
    if np.isfinite(spread_live) and np.isfinite(tick):
        spread_live = max(spread_live, tick)

    return LiveSnapshot(
        symbol=symbol, session_date=d, as_of=as_of.isoformat(timespec="seconds"), source=source, phase=phase,
        last_bar=sess["ts"].iloc[-1].isoformat() if not sess.empty else None, n_bars=len(sess),
        last_price=last_price, ref_price=float(prev_close), adv=adv, adv_value=adv_value, sigma_daily=sigma,
        vol_so_far=vol_so_far, expected_share=exp_share, volume_ratio_raw=vol_raw, volume_ratio=vol_ratio,
        sigma_ratio=sigma_ratio, sigma_live=sigma_live, spread_base_bps=base, spread_base_label=base_label,
        spread_ratio=spread_ratio, spread_live_bps=spread_live, start_bin=start_bin, start_fraction=frac,
        next_session=phase == "closed", profile=profile,
    )


# ------------------------------------------------------------------ lấy dữ liệu phiên
def fetch_session_bars_rest(auth, symbol: str, day: date, lookback_days: int = 7) -> pd.DataFrame:
    """Nến 1 phút của phiên `day` qua REST; nếu ngày đó chưa/không có phiên (cuối tuần, nghỉ lễ, trước giờ mở cửa)
    thì lùi dần về phiên gần nhất trong `lookback_days` ngày."""
    from data.cleaning import clean_frame, normalize_bar  # noqa: PLC0415
    from ssi_api.client import fetch_ohlc  # noqa: PLC0415

    for back in range(lookback_days + 1):
        d = day - timedelta(days=back)
        if d.weekday() >= 5:
            continue
        rows = [b for b in (normalize_bar(r) for r in fetch_ohlc(auth, symbol, "1m", d, d)) if b]
        if rows:
            return clean_frame(pd.DataFrame(rows))
    return pd.DataFrame()


def fetch_prev_close_rest(auth, symbol: str, session_date: str) -> float:
    """Giá đóng cửa của phiên liền trước `session_date` qua REST (nến ngày)."""
    from data.cleaning import normalize_bar  # noqa: PLC0415
    from ssi_api.client import fetch_ohlc  # noqa: PLC0415

    d = date.fromisoformat(session_date)
    rows = [b for b in (normalize_bar(r) for r in fetch_ohlc(auth, symbol, "1d", d - timedelta(days=14), d)) if b]
    prev = [r for r in rows if r["trading_date"] < session_date]
    return float(prev[-1]["close"]) if prev else float("nan")


def stored_session_dates(bars_dates: list[str]) -> list[str]:
    """Các phiên đã lưu có thể phát lại (cần ít nhất 3 phiên trước đó để có hồ sơ khối lượng)."""
    ds = sorted(set(map(str, bars_dates)))
    return ds[3:]


def combine_as_of(day: date, t: time, tz) -> pd.Timestamp:
    return pd.Timestamp(datetime.combine(day, t), tz=tz)
