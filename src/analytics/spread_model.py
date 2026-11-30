"""Spread dùng trong mô hình chi phí — hướng "kết hợp":

1. Mỗi ngày, mỗi mã tính hai loại spread và lưu vào bảng spread_daily:
   - 'quote': spread niêm yết THẬT, trung bình theo thời gian trên sổ lệnh X-QUOTE (chỉ khớp lệnh liên tục)
   - 'est'  : spread ƯỚC LƯỢNG từ nến 1 phút = max(1 bước giá, Abdi–Ranaldo)  (finance/spread_estimators.py)
2. Kiểm chứng: ở những (mã, ngày) có cả hai → đo sai số của ước lượng (MAE, lệch, tương quan thứ hạng).
3. Hiệu chỉnh CỘNG: bù = median(thật − ước lượng) theo nhóm thanh khoản (tam phân vị GTGD bình quân).
   Lý do chọn phép cộng: ~90% ước lượng đúng bằng 1 bước giá, còn spread thật = 1 bước giá + phần vượt
   (sổ lệnh thưa, chênh 2 bước) — sai lệch có dạng cộng. Kiểm định ngoài mẫu theo ngày
   (`out_of_sample_spread`) cho thấy hệ số NHÂN median(thật/ước lượng) làm MAE tăng, nhất là ở nhóm
   thanh khoản thấp, nên đã bỏ; phép cộng giảm MAE so với ước lượng thô.
4. Khi dùng: mã có đủ sổ lệnh thật → dùng spread thật; nếu không → ước lượng + bù của nhóm
   (không thấp hơn 1 bước giá).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from data.storage import Storage
from finance.spread import add_spread_columns
from finance.spread_estimators import continuous_mask, daily_spread_estimates

MIN_QUOTES_PER_DAY = 300   # ít hơn → phiên thu không đủ để coi là spread thật của ngày đó
EST_LOOKBACK_DAYS = 10
TIERS = ("cao", "vừa", "thấp")


# ------------------------------------------------------------------ sàn giao dịch của từng mã
def load_boards(universe_path: Path) -> dict[str, str]:
    try:
        info = json.loads(Path(universe_path).read_text(encoding="utf-8")).get("info", {})
        return {s: str(v.get("board") or "HOSE") for s, v in info.items()}
    except (OSError, ValueError):
        return {}


def load_universe(universe_path: Path) -> list[str]:
    """Danh sách mã của rổ đã chốt (data_sample/universe.json); rỗng nếu không đọc được."""
    try:
        return [str(s).upper() for s in json.loads(Path(universe_path).read_text(encoding="utf-8")).get("symbols", [])]
    except (OSError, ValueError):
        return []


def in_universe(symbols: list[str], universe_path: Path) -> list[str]:
    """Giữ các mã thuộc rổ đã chốt. DB có thể chứa mã ngoài rổ (vd. DGC, HAH: rổ 49 mã chạy thử sáng 17/11)."""
    u = set(load_universe(universe_path))
    return [s for s in symbols if s in u] if u else list(symbols)


# ------------------------------------------------------------------ tính & lưu spread theo ngày
def quote_spread_by_day(quotes: pd.DataFrame, board: str = "HOSE") -> pd.DataFrame:
    """[trading_date, spread_bps, n_obs] — trung bình theo thời gian, chỉ khớp lệnh liên tục của sàn `board`."""
    q = add_spread_columns(quotes)
    if q.empty:
        return pd.DataFrame(columns=["trading_date", "spread_bps", "n_obs"])
    q = q[continuous_mask(q["ts"], board)].sort_values("ts")
    rows = []
    for d, g in q.groupby("trading_date"):
        w = (g["ts"].shift(-1) - g["ts"]).dt.total_seconds().fillna(0).clip(0, 600).to_numpy()
        sp = g["spread_bps"].to_numpy()
        val = float(np.average(sp, weights=w)) if w.sum() > 0 else float(sp.mean())
        rows.append({"trading_date": d, "spread_bps": val, "n_obs": len(g)})
    return pd.DataFrame(rows)


def update_spread_daily(storage: Storage, symbols: list[str], boards: dict[str, str],
                        only_date: str | None = None, since: str | None = None) -> int:
    """Tính lại spread 'quote' (các ngày có sổ lệnh) và 'est' (các ngày có nến) rồi lưu.

    only_date: chỉ ngày đó; since: các ngày từ ngày đó trở đi (sổ lệnh). Spread ước lượng luôn tính lại (rẻ).
    """
    out: list[dict] = []
    have = storage.quote_dates()
    for sym in symbols:
        dates = have.loc[have["symbol"] == sym, "trading_date"].tolist()
        if only_date:
            dates = [d for d in dates if d == only_date]
        if since:
            dates = [d for d in dates if str(d) >= since]
        for d in dates:
            for _, r in quote_spread_by_day(storage.load_quotes(sym, d, d), boards.get(sym, "HOSE")).iterrows():
                out.append({"symbol": sym, "trading_date": r["trading_date"], "source": "quote",
                            "spread_bps": r["spread_bps"], "n_obs": int(r["n_obs"])})
        est = daily_spread_estimates(storage.load_bars(sym), boards.get(sym, "HOSE"))
        for _, r in est.iterrows():
            out.append({"symbol": sym, "trading_date": r["trading_date"], "source": "est",
                        "spread_bps": r["est_bps"], "n_obs": int(r["n_bars"]), "tick_bps": r["tick_bps"],
                        "ar_bps": r["ar_bps"], "cs_bps": r["cs_bps"]})
    return storage.upsert_spread_daily(out)


def refresh_spread_daily_if_stale(storage: Storage, symbols: list[str], boards: dict[str, str]) -> int:
    """Dùng cho giao diện: chỉ tính khi sổ lệnh/nến có ngày mới hơn bảng spread_daily (run_daily đã tính sau mỗi phiên).

    Trả về số dòng đã ghi (0 = dữ liệu đã mới, không tính gì).
    """
    q = storage._read("SELECT MAX(trading_date) AS d FROM quotes")["d"].iloc[0]
    b = storage._read("SELECT MAX(trading_date) AS d FROM bars_1m")["d"].iloc[0]
    sd = storage._read("SELECT source, MAX(trading_date) AS d FROM spread_daily GROUP BY source")
    have = dict(zip(sd["source"], sd["d"])) if not sd.empty else {}
    quote_ok = q is None or (have.get("quote") is not None and str(have["quote"]) >= str(q))
    est_ok = b is None or (have.get("est") is not None and str(have["est"]) >= str(b))
    if quote_ok and est_ok:
        return 0
    since = None if have.get("quote") is None else str(have["quote"])
    return update_spread_daily(storage, symbols, boards, since=since)


# ------------------------------------------------------------------ kiểm chứng & hiệu chỉnh
def paired_observations(storage: Storage) -> pd.DataFrame:
    """Các (mã, ngày) có cả spread thật (đủ quote) lẫn ước lượng."""
    sd = storage.load_spread_daily()
    if sd.empty:
        return pd.DataFrame()
    real = sd[(sd["source"] == "quote") & (sd["n_obs"] >= MIN_QUOTES_PER_DAY)]
    est = sd[sd["source"] == "est"]
    m = real[["symbol", "trading_date", "spread_bps", "n_obs"]].rename(columns={"spread_bps": "real_bps"}).merge(
        est[["symbol", "trading_date", "spread_bps", "tick_bps", "ar_bps", "cs_bps"]].rename(
            columns={"spread_bps": "est_bps"}), on=["symbol", "trading_date"])
    return m.dropna(subset=["real_bps", "est_bps"])


def _liquidity_values(storage: Storage, symbols: list[str]) -> pd.Series:
    vals = {}
    for s in symbols:
        d = storage.load_daily(s, lookback_days=20)
        vals[s] = float(d["value"].mean()) if not d.empty else np.nan
    return pd.Series(vals, dtype=float)


def accuracy_table(pairs: pd.DataFrame) -> pd.DataFrame:
    """Sai số từng cách ước lượng so với spread thật (bps)."""
    rows = []
    for col, name in (("est_bps", "Ước lượng thô = max(bước giá, A–R)"), ("tick_bps", "Chỉ 1 bước giá"),
                      ("ar_bps", "Abdi–Ranaldo (2017)"), ("cs_bps", "Corwin–Schultz (2012)")):
        p = pairs.dropna(subset=[col])
        if p.empty:
            continue
        err = p[col] - p["real_bps"]
        by_sym = p.groupby("symbol")[["real_bps", col]].median()
        # Spearman = Pearson trên thứ hạng (tự tính để không phụ thuộc scipy)
        rank = (by_sym["real_bps"].rank().corr(by_sym[col].rank()) if len(by_sym) >= 3 else np.nan)
        rows.append({"cách ước lượng": name, "n (mã×ngày)": len(p), "MAE bps": err.abs().mean(),
                     "lệch TB bps": err.mean(), "sai số tương đối median %": (err.abs() / p["real_bps"]).median() * 100,
                     "tương quan thứ hạng (Spearman, theo mã)": rank})
    return pd.DataFrame(rows)


@dataclass
class SpreadCalibration:
    """Bù CỘNG (bps) cho spread ước lượng theo nhóm thanh khoản: spread = ước lượng + offsets[nhóm].

    File JSON cũ chỉ có `factors` (hệ số nhân) vẫn đọc được: khi không có `offsets`, dùng phép nhân như trước.
    """
    thresholds: tuple[float, float] | None   # ngưỡng GTGD (VND) chia 3 nhóm thanh khoản
    offsets: dict[str, float]                 # nhóm → bù (bps) = median(thật − ước lượng)
    n_pairs: int
    factors: dict[str, float] | None = None   # chỉ còn để đọc file hiệu chỉnh kiểu cũ

    def tier(self, adv_value: float) -> str:
        if self.thresholds is None or adv_value is None or np.isnan(adv_value):
            return "vừa"
        lo, hi = self.thresholds
        return "cao" if adv_value >= hi else ("vừa" if adv_value >= lo else "thấp")

    def offset(self, adv_value: float) -> float:
        return self.offsets.get(self.tier(adv_value), self.offsets.get("tất cả", 0.0))

    def apply(self, est_bps: float, adv_value: float, tick_bps: float | None = None) -> float:
        """Spread đã hiệu chỉnh; không thấp hơn 1 bước giá (spread niêm yết không thể nhỏ hơn)."""
        if est_bps is None or np.isnan(est_bps):
            return float("nan")
        if self.factors and not self.offsets:            # file cũ
            f = self.factors.get(self.tier(adv_value), self.factors.get("tất cả", 1.0))
            v = est_bps * f
        else:
            v = est_bps + self.offset(adv_value)
        if tick_bps is not None and np.isfinite(tick_bps):
            v = max(v, tick_bps)
        return float(max(v, 0.0))

    def describe(self, adv_value: float) -> str:
        if self.factors and not self.offsets:
            return f"×{self.factors.get(self.tier(adv_value), self.factors.get('tất cả', 1.0)):.2f}"
        return f"{self.offset(adv_value):+.1f} bps"

    def to_json(self) -> str:
        return json.dumps({"method": "additive", "thresholds": self.thresholds, "offsets": self.offsets,
                           "n_pairs": self.n_pairs}, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: Path) -> "SpreadCalibration":
        try:
            d = json.loads(Path(path).read_text(encoding="utf-8"))
            th = tuple(d["thresholds"]) if d.get("thresholds") else None
            if "offsets" in d:
                return cls(th, {k: float(v) for k, v in d["offsets"].items()}, int(d.get("n_pairs", 0)))
            return cls(th, {}, int(d.get("n_pairs", 0)), {k: float(v) for k, v in d["factors"].items()})
        except (OSError, ValueError, KeyError):
            return cls(None, {"tất cả": 0.0}, 0)


def _tier_thresholds(liq: pd.Series) -> tuple[float, float] | None:
    liq = liq.dropna()
    return (float(liq.quantile(1 / 3)), float(liq.quantile(2 / 3))) if len(liq) >= 6 else None


def _fit_offsets(pairs: pd.DataFrame, tiers: pd.Series, min_pairs: int = 5) -> dict[str, float]:
    diff = pairs["real_bps"] - pairs["est_bps"]
    out = {"tất cả": float(diff.median())} if len(diff) else {"tất cả": 0.0}
    for t in TIERS:
        d = diff[tiers == t]
        if len(d) >= min_pairs:
            out[t] = float(d.median())
    return out


def _fit_ratios(pairs: pd.DataFrame, tiers: pd.Series, min_pairs: int = 5) -> dict[str, float]:
    ratio = pairs["real_bps"] / pairs["est_bps"]
    out = {"tất cả": float(ratio.median())} if len(ratio) else {"tất cả": 1.0}
    for t in TIERS:
        r = ratio[tiers == t]
        if len(r) >= min_pairs:
            out[t] = float(r.median())
    return out


def fit_calibration(storage: Storage, symbols: list[str], pairs: pd.DataFrame | None = None,
                    min_pairs: int = 5, liq: pd.Series | None = None) -> SpreadCalibration:
    pairs = paired_observations(storage) if pairs is None else pairs
    liq = _liquidity_values(storage, symbols) if liq is None else liq
    cal = SpreadCalibration(_tier_thresholds(liq), {"tất cả": 0.0}, len(pairs))
    if pairs.empty:
        return cal
    tiers = pairs["symbol"].map(lambda s: cal.tier(liq.get(s, np.nan)))
    cal.offsets = _fit_offsets(pairs, tiers, min_pairs)
    return cal


def out_of_sample_spread(pairs: pd.DataFrame, liq: pd.Series, min_train_days: int = 3,
                         min_pairs: int = 5) -> pd.DataFrame:
    """Kiểm định NGOÀI MẪU theo thời gian (expanding window): với mỗi ngày d, chỉ dùng các ngày trước d để
    fit hiệu chỉnh rồi đo sai số trên ngày d. Gộp mọi ngày test.

    So ba cách: ước lượng thô, thô + bù cộng (app dùng), thô × hệ số nhân (cách cũ, để đối chiếu).
    Trả về [cách, nhóm, n, MAE bps, lệch TB bps] cho từng nhóm thanh khoản và 'tất cả'.
    Lưu ý: nhóm thanh khoản gán theo GTGD 20 phiên gần nhất (đặc tính ổn định của mã, không dùng spread).
    """
    cols = ["cách", "nhóm", "n", "MAE bps", "lệch TB bps"]
    if pairs is None or pairs.empty:
        return pd.DataFrame(columns=cols)
    th = _tier_thresholds(liq)
    probe = SpreadCalibration(th, {}, 0)
    p = pairs.copy()
    p["tier"] = p["symbol"].map(lambda s: probe.tier(liq.get(s, np.nan)))
    tick = p["tick_bps"] if "tick_bps" in p else pd.Series(np.nan, index=p.index)
    p["tick"] = pd.to_numeric(tick, errors="coerce")
    days = sorted(p["trading_date"].unique())
    errs: list[pd.DataFrame] = []
    for i in range(min_train_days, len(days)):
        tr, te = p[p["trading_date"].isin(days[:i])], p[p["trading_date"] == days[i]]
        off = SpreadCalibration(th, _fit_offsets(tr, tr["tier"], min_pairs), len(tr))
        mul = SpreadCalibration(th, {}, len(tr), _fit_ratios(tr, tr["tier"], min_pairs))
        # dùng đúng nhóm đã gán (không qua GTGD) để so sánh công bằng
        add_pred = [max(e + off.offsets.get(t, off.offsets["tất cả"]), k if np.isfinite(k) else 0.0)
                    for e, t, k in zip(te["est_bps"], te["tier"], te["tick"])]
        mul_pred = [max(e * mul.factors.get(t, mul.factors["tất cả"]), k if np.isfinite(k) else 0.0)
                    for e, t, k in zip(te["est_bps"], te["tier"], te["tick"])]
        for name, pred in (("Ước lượng thô", te["est_bps"].to_numpy()),
                           ("Thô + bù cộng theo nhóm (app dùng)", np.array(add_pred)),
                           ("Thô × hệ số nhân theo nhóm (cách cũ)", np.array(mul_pred))):
            errs.append(pd.DataFrame({"cách": name, "nhóm": te["tier"].to_numpy(),
                                      "err": pred - te["real_bps"].to_numpy()}))
    if not errs:
        return pd.DataFrame(columns=cols)
    e = pd.concat(errs, ignore_index=True)
    rows = []
    order = ["Ước lượng thô", "Thô + bù cộng theo nhóm (app dùng)", "Thô × hệ số nhân theo nhóm (cách cũ)"]
    for name in order:
        g = e[e["cách"] == name]
        for t in ("tất cả",) + TIERS:
            gg = g if t == "tất cả" else g[g["nhóm"] == t]
            if len(gg):
                rows.append({"cách": name, "nhóm": t, "n": len(gg), "MAE bps": float(gg["err"].abs().mean()),
                             "lệch TB bps": float(gg["err"].mean())})
    return pd.DataFrame(rows, columns=cols)


# ------------------------------------------------------------------ chọn spread khi dùng
@dataclass
class SpreadChoice:
    spread_bps: float
    source: str        # 'quote' | 'est' | 'none'
    label: str
    n_days: int


def choose_spread(storage: Storage, symbol: str, cal: SpreadCalibration, adv_value: float) -> SpreadChoice:
    sd = storage.load_spread_daily(symbol)
    real = sd[(sd["source"] == "quote") & (sd["n_obs"] >= MIN_QUOTES_PER_DAY)] if not sd.empty else sd
    if not real.empty:
        v = float(real["spread_bps"].median())
        return SpreadChoice(v, "quote", f"sổ lệnh thật ({len(real)} phiên)", len(real))
    est = sd[sd["source"] == "est"].tail(EST_LOOKBACK_DAYS) if not sd.empty else sd
    if not est.empty and est["spread_bps"].notna().any():
        ticks = pd.to_numeric(est["tick_bps"], errors="coerce").dropna() if "tick_bps" in est else pd.Series(dtype=float)
        tick = float(ticks.median()) if len(ticks) else np.nan
        v = cal.apply(float(est["spread_bps"].median()), adv_value, tick)
        return SpreadChoice(v, "est", f"ước lượng từ nến ({len(est)} phiên, {cal.describe(adv_value)})", len(est))
    return SpreadChoice(float("nan"), "none", "chưa có dữ liệu", 0)
