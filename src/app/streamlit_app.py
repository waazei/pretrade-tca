"""TCA-VN — giao diện ước lượng chi phí thực thi & lịch chia lệnh.

Chạy từ thư mục gốc dự án:  streamlit run src/app/streamlit_app.py
Bố cục theo kiểu màn hình giao dịch của các công ty chứng khoán VN: thanh trạng thái, dòng thông tin mã,
ba cột (phiếu lệnh | chi phí ước tính | sổ lệnh 3 mức giá) và các tab chi tiết.
Quy ước bảng giá: giá theo nghìn đồng, tô màu theo giá tham chiếu (xanh tăng, đỏ giảm, vàng tham chiếu,
tím trần, xanh lơ sàn); giá trị giao dịch theo tỷ đồng. Giao diện sáng cố định.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402

from analytics.calibration import calibrate  # noqa: E402
from analytics.evaluation import schedule_value_test, summarize_schedule_test, walk_forward_k  # noqa: E402
from analytics.metrics import compute_symbol_metrics, latest_book_cost, profile_for  # noqa: E402
from analytics.ranking import cost_to_trade_table, spread_heatmap  # noqa: E402
from analytics.spread_model import (SpreadCalibration, accuracy_table, load_boards,  # noqa: E402
                                   paired_observations, refresh_spread_daily_if_stale)
from data.storage import Storage  # noqa: E402
from finance.impact import DEFAULT_K, estimate_cost, liquidity_tier  # noqa: E402
from finance.schedule import pov_schedule, recommend_horizon, required_participation, vwap_schedule  # noqa: E402
from finance.simulate import simulate_execution  # noqa: E402
from finance.spread_estimators import tick_size  # noqa: E402
from finance.volume_profile import session_bins  # noqa: E402
from ssi_api.config import SPREAD_CAL_PATH, VN_TZ, get_settings  # noqa: E402

st.set_page_config(page_title="TCA/VN, chi phí thực thi lệnh lớn", page_icon=":material/candlestick_chart:",
                   layout="wide", initial_sidebar_state="collapsed")

# ================================================================ bảng màu (nền sáng, quy ước bảng giá VN)
BG, SURF, RAISE, LINE, INK, MUTED = "#F2F4F6", "#FFFFFF", "#F6F8F9", "#DFE4E8", "#121A21", "#5E6B75"
ACCENT = "#1E5BB8"                     # màu thao tác/biểu đồ (xanh dương đậm, tách biệt với xanh lơ "sàn")
UP, DOWN, REF, CEIL, FLOOR = "#0E9F6E", "#D93B4B", "#B7860B", "#8E44D9", "#0A93B8"
GREEN, AMBER, RED = UP, REF, DOWN      # thang chi phí: rẻ / trung bình / đắt
DOT = "#C3CBD1"
SCALE = ["#FFFFFF", "#9DB9E3", ACCENT]
DISPLAY = "'Space Grotesk', 'Be Vietnam Pro', sans-serif"
BODY = "'Be Vietnam Pro', sans-serif"
MODE = "light"

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@400;500;600&family=Space+Grotesk:wght@500;600;700&display=swap');
.block-container {{ padding-top: 0.8rem; padding-bottom: 2rem; max-width: 1440px; }}
[data-testid="stSidebar"], [data-testid="collapsedControl"] {{ display: none; }}
[data-testid="stVerticalBlock"] {{ gap: 0.6rem; }}

/* thanh trên cùng */
.appbar {{ display:flex; align-items:center; justify-content:space-between; gap:16px; background:{SURF};
          border:1px solid {LINE}; border-radius:6px; padding:9px 16px; margin-bottom:8px; }}
.appbar .left {{ display:flex; align-items:center; gap:18px; }}
.logo {{ font-family:{DISPLAY}; font-weight:700; font-size:19px; color:{INK}; letter-spacing:-0.02em; }}
.logo span {{ color:{ACCENT}; }}
.appbar .nav {{ font-size:13px; color:{MUTED}; padding-left:18px; border-left:1px solid {LINE}; }}
.appbar .right {{ display:flex; align-items:center; gap:14px; font-size:12.5px; color:{MUTED}; }}
.appbar .right b {{ color:{INK}; font-weight:500; font-variant-numeric:tabular-nums; }}
.pill {{ display:inline-flex; align-items:center; gap:7px; padding:3px 10px; border-radius:999px;
        border:1px solid {LINE}; background:{RAISE}; color:{INK}; font-size:12px; }}
.pill i {{ width:7px; height:7px; border-radius:50%; display:inline-block; }}

/* dòng thông tin mã */
.symbar {{ display:flex; align-items:center; gap:28px; flex-wrap:wrap; background:{SURF}; border:1px solid {LINE};
          border-radius:6px; padding:12px 18px; margin-bottom:8px; }}
.sym {{ display:flex; align-items:baseline; gap:10px; }}
.sym .code {{ font-family:{DISPLAY}; font-weight:700; font-size:26px; color:{INK}; letter-spacing:-0.01em; }}
.tagx {{ font-size:11px; color:{MUTED}; border:1px solid {LINE}; border-radius:3px; padding:1px 6px; }}
.px {{ display:flex; align-items:baseline; gap:10px; }}
.px .p {{ font-family:{DISPLAY}; font-weight:600; font-size:26px; font-variant-numeric:tabular-nums; }}
.px .c {{ font-size:13.5px; font-variant-numeric:tabular-nums; font-weight:500; }}
.kv {{ display:flex; gap:22px; flex-wrap:wrap; margin-left:auto; }}
.kv div {{ font-size:12px; color:{MUTED}; line-height:1.35; }}
.kv b {{ display:block; font-size:14px; color:{INK}; font-weight:600; font-family:{DISPLAY}; font-variant-numeric:tabular-nums; }}

/* panel */
.st-key-p_ticket, .st-key-p_cost, .st-key-p_book, .st-key-p_tabs {{ background:{SURF}; }}
.ph {{ display:flex; justify-content:space-between; align-items:baseline; margin:-2px 0 8px 0; padding-bottom:8px;
      border-bottom:1px solid {LINE}; }}
.ph b {{ font-size:13.5px; font-weight:600; color:{INK}; }}
.ph span {{ font-size:12px; color:{MUTED}; }}

/* Mua xanh / Bán đỏ như phiếu lệnh của CTCK */
.st-key-side button {{ font-weight:600; }}
.st-key-side button[aria-checked="true"]:first-child {{ background:{UP}; border-color:{UP}; }}
.st-key-side button[aria-checked="true"]:last-child {{ background:{DOWN}; border-color:{DOWN}; }}
.st-key-side button[aria-checked="true"] p {{ color:#fff; }}

/* chi phí */
.order-line {{ font-size:13px; color:{MUTED}; }}
.order-line b {{ color:{INK}; font-weight:600; }}
.cost {{ display:flex; align-items:flex-end; justify-content:space-between; gap:16px; flex-wrap:wrap; margin:6px 0 4px 0; }}
.cost .num {{ font-family:{DISPLAY}; font-size:46px; font-weight:600; line-height:1; letter-spacing:-0.03em;
             font-variant-numeric:tabular-nums; }}
.cost .num small {{ font-size:17px; font-weight:500; color:{MUTED}; margin-left:6px; letter-spacing:0; }}
.cost .vnd {{ font-size:13.5px; color:{INK}; margin-top:6px; font-variant-numeric:tabular-nums; }}
.chip {{ display:inline-block; font-size:12px; font-weight:600; padding:4px 10px; border-radius:4px; }}
.rank {{ font-size:12px; color:{MUTED}; margin-top:6px; text-align:right; }}
.grid4 {{ display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); border:1px solid {LINE}; border-radius:4px; margin-top:10px; }}
.grid4 div {{ padding:8px 10px; border-left:1px solid {LINE}; font-size:11.5px; color:{MUTED}; line-height:1.35; }}
.grid4 div:first-child {{ border-left:none; }}
.grid4 b {{ display:block; font-size:15px; color:{INK}; font-weight:600; font-family:{DISPLAY}; font-variant-numeric:tabular-nums; }}
.split {{ display:flex; height:6px; border-radius:2px; overflow:hidden; margin:12px 0 6px 0; background:{LINE}; }}
.split div {{ height:100%; }}
.split-legend {{ display:flex; gap:18px; font-size:12px; color:{MUTED}; flex-wrap:wrap; }}
.split-legend b {{ color:{INK}; font-weight:600; font-variant-numeric:tabular-nums; }}
.split-legend i {{ display:inline-block; width:9px; height:9px; border-radius:2px; margin-right:6px; vertical-align:-1px; }}
.note {{ font-size:13px; line-height:1.6; color:{INK}; padding:9px 12px; margin-top:10px; background:{RAISE};
        border-left:2px solid {ACCENT}; border-radius:0 4px 4px 0; }}
.note.warn {{ border-left-color:{REF}; background:#FBF6EA; }}

/* sổ lệnh */
table.book {{ width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; font-size:13px; }}
table.book th {{ font-size:11.5px; font-weight:500; color:{MUTED}; text-align:right; padding:4px 6px; border-bottom:1px solid {LINE}; }}
table.book td {{ text-align:right; padding:6px 6px; border-bottom:1px solid {RAISE}; }}
table.book td.p {{ font-weight:600; }}
table.book td.bidv {{ background:linear-gradient(to left, {UP}14 var(--w), transparent var(--w)); }}
table.book td.askv {{ background:linear-gradient(to right, {DOWN}14 var(--w), transparent var(--w)); }}
.kvl {{ display:grid; grid-template-columns:1fr auto; gap:5px 10px; font-size:12.5px; color:{MUTED}; margin-top:10px; }}
.kvl b {{ color:{INK}; font-weight:600; text-align:right; font-variant-numeric:tabular-nums; }}
.sub {{ font-size:11.5px; color:{MUTED}; margin-top:8px; line-height:1.5; }}

.chart-title {{ font-weight:600; font-size:13.5px; color:{INK}; margin:0; }}
.chart-sub {{ font-size:12px; color:{MUTED}; margin:0 0 4px 0; }}
.big-stat .v {{ font-family:{DISPLAY}; font-size:32px; font-weight:600; color:{INK}; line-height:1; font-variant-numeric:tabular-nums; }}
.big-stat .l {{ font-size:12.5px; color:{MUTED}; margin-top:6px; line-height:1.5; }}
.method p, .method li {{ font-size:13.5px; line-height:1.7; color:{INK}; }}
.foot {{ font-size:12px; color:{MUTED}; padding:10px 2px 0 2px; display:flex; justify-content:space-between; gap:16px; flex-wrap:wrap; }}
div[data-testid="stTabs"] button p {{ font-size:13.5px; font-weight:600; }}
div[data-testid="stMetricValue"] {{ font-family:{DISPLAY}; }}
@media (max-width: 1100px) {{ .kv {{ margin-left:0; }} .grid4 {{ grid-template-columns:repeat(2, minmax(0,1fr)); }} }}
</style>
""", unsafe_allow_html=True)


def plot_layout(fig: go.Figure, height: int = 320, **kw) -> go.Figure:
    fig.update_layout(height=height, font=dict(family=BODY, size=12, color=INK), paper_bgcolor="rgba(0,0,0,0)",
                      plot_bgcolor="rgba(0,0,0,0)", margin=dict(l=4, r=4, t=30, b=8),
                      hoverlabel=dict(font_family=BODY, bgcolor=SURF, bordercolor=LINE, font_color=INK),
                      legend=dict(orientation="h", y=1.1, x=0, font=dict(size=12, color=MUTED)), **kw)
    fig.update_xaxes(gridcolor=LINE, linecolor=LINE, zeroline=False, tickfont=dict(color=MUTED))
    fig.update_yaxes(gridcolor=LINE, linecolor=LINE, zeroline=False, tickfont=dict(color=MUTED))
    return fig


def panel_head(title: str, meta: str = "") -> None:
    st.markdown(f'<div class="ph"><b>{title}</b><span>{meta}</span></div>', unsafe_allow_html=True)


# ================================================================ định dạng số kiểu Việt Nam
def vn(x, d: int = 0) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    s = f"{x:,.{d}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def bps(x, d: int = 1) -> str:
    return "—" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{vn(x, d)} bps"


def money(x: float) -> str:
    if x is None or not np.isfinite(x):
        return "—"
    if abs(x) >= 1e9:
        return f"{vn(x / 1e9, 2)} tỷ đồng"
    if abs(x) >= 1e6:
        return f"{vn(x / 1e6, 1)} triệu đồng"
    return f"{vn(x)} đồng"


def tier_color(rank_share: float) -> tuple[str, str]:
    """Màu theo vị trí trong rổ, đúng quy ước bảng giá: 1/3 rẻ nhất xanh, giữa vàng, 1/3 đắt nhất đỏ."""
    if np.isnan(rank_share):
        return MUTED, "Chưa xếp hạng trong rổ"
    if rank_share <= 1 / 3:
        return GREEN, "Thuộc nhóm rẻ nhất rổ"
    if rank_share <= 2 / 3:
        return AMBER, "Ở mức giữa rổ"
    return RED, "Thuộc nhóm đắt nhất rổ"


# ================================================================ dữ liệu
settings = get_settings()
DB_PATH = settings.db_path
if not DB_PATH.exists():
    st.error("Chưa có dữ liệu. Điền `.env`, chạy `python scripts/fetch_history.py` (nến lịch sử) "
             "rồi `python scripts/run_daily.py` trong giờ giao dịch.")
    st.stop()


@st.cache_resource
def get_storage(path: str) -> Storage:
    return Storage(path)


@st.cache_data(ttl=600, show_spinner="Đang kiểm tra dữ liệu spread mới…")
def refresh_spreads(db_path: str, universe_path: str) -> int:
    # run_daily đã tính spread sau mỗi phiên; ở đây chỉ bù khi có ngày mới chưa tính (thường mất 0 giây)
    stg = Storage(db_path)
    return refresh_spread_daily_if_stale(stg, stg.symbols(), load_boards(Path(universe_path)))


@st.cache_data(ttl=1800, show_spinner="Đang tính chi phí cho cả rổ (lần đầu khoảng 20 giây)…")
def basket_table(db_path: str, order_value: float, k: float, cal_json: str) -> pd.DataFrame:
    stg = Storage(db_path)
    return cost_to_trade_table(stg, stg.symbols(), order_value, k, SpreadCalibration.load(SPREAD_CAL_PATH))


@st.cache_data(ttl=3600, show_spinner="Đang hiệu chuẩn k từ nến 1 phút…")
def calibrated_k(db_path: str) -> tuple[float, int, float]:
    stg = Storage(db_path)
    c, _ = calibrate(stg, stg.symbols())
    return float(c.k_ols), int(c.n_obs), float(c.r2)


storage = get_storage(str(DB_PATH))
try:
    refresh_spreads(str(DB_PATH), str(settings.universe_path))
except Exception as exc:  # noqa: BLE001
    st.warning(f"Chưa cập nhật được spread: {exc}")
status = storage.status()
spread_cal = SpreadCalibration.load(SPREAD_CAL_PATH)
symbols = storage.symbols()
boards = load_boards(settings.universe_path)
try:
    import json as _json
    universe_src = {s: str(v.get("source") or "") for s, v in
                    _json.loads(Path(settings.universe_path).read_text(encoding="utf-8")).get("info", {}).items()}
except (OSError, ValueError):
    universe_src = {}
if not symbols:
    st.error("Cơ sở dữ liệu chưa có mã nào. Chạy `python scripts/fetch_history.py`.")
    st.stop()


# ================================================================ thanh trên cùng: tên sản phẩm, rổ, trạng thái dữ liệu
now = datetime.now(ZoneInfo(VN_TZ))
lg = status["log"]
hb = lg[lg["event"].isin(["heartbeat", "start", "connection"])] if not lg.empty else lg
if not hb.empty and (now - pd.to_datetime(hb["ts"].iloc[0])).total_seconds() < 180:
    live_dot, live_txt = UP, "Đang nhận dữ liệu realtime"
elif not hb.empty:
    live_dot, live_txt = MUTED, f"Bộ thu dừng lúc {pd.to_datetime(hb['ts'].iloc[0]):%H:%M %d/%m}"
else:
    live_dot, live_txt = MUTED, "Chưa chạy bộ thu realtime"
last_q = status["quotes"]["last_ts"] or ""
st.markdown(f"""
<div class="appbar">
  <div class="left"><span class="logo">TCA<span>/</span>VN</span>
    <span class="nav">Ước lượng chi phí và lịch chia lệnh cho lệnh lớn, cổ phiếu HOSE và HNX</span></div>
  <div class="right">{f'Sổ lệnh mới nhất <b>{last_q[11:19]} {last_q[8:10]}/{last_q[5:7]}</b>' if last_q else ''}
    <span class="pill"><i style="background:{live_dot}"></i>{live_txt}</span></div>
</div>""", unsafe_allow_html=True)

# ================================================================ lựa chọn mã (phiếu lệnh) — cần trước dòng thông tin mã
default_sym = symbols.index("TCB") if "TCB" in symbols else 0
symbar_slot = st.empty()           # dòng thông tin mã nằm trên ba cột nhưng phụ thuộc mã chọn trong phiếu lệnh
c_ticket, c_cost, c_book = st.columns([0.95, 1.75, 1.05], gap="small")

with c_ticket:
    with st.container(border=True, key="p_ticket"):
        panel_head("Phiếu lệnh giả định", "không gửi lệnh tới sàn")
        side = st.segmented_control("Chiều lệnh", ["Mua", "Bán"], default="Mua", width="stretch", key="side",
                                    label_visibility="collapsed") or "Mua"
        side_key = "buy" if side == "Mua" else "sell"
        symbol = st.selectbox("Mã cổ phiếu", symbols, index=default_sym,
                              format_func=lambda s: f"{s}   {boards.get(s, '')}")
        order_bn = st.number_input("Giá trị lệnh (tỷ đồng)", min_value=0.1, max_value=500.0, value=2.0, step=0.5,
                                   format="%.1f")
        order_value = order_bn * 1e9
        bins = session_bins() + ["15:00"]
        start_bin, end_bin = st.select_slider("Khung giờ thực thi", options=bins, value=("09:00", "15:00"))
        participation = st.slider("Tối đa % khối lượng thị trường mỗi 15 phút", 5, 50, 20, 5,
                                  help="Giới hạn tham gia (POV): mỗi lệnh con không vượt tỷ lệ này so với khối lượng "
                                       "khớp của thị trường trong cùng khung 15 phút.") / 100
        use_cal = st.toggle("Dùng hệ số k hiệu chuẩn", value=False,
                            help="Mặc định k = 0,6 theo tài liệu. Bật để dùng k ước lượng từ nến 1 phút của rổ mã.")

k, k_note = DEFAULT_K, "k = 0,6 theo tài liệu"
if use_cal:
    try:
        k_cal, n_obs, r2 = calibrated_k(str(DB_PATH))
        if np.isfinite(k_cal) and k_cal > 0:
            k = float(np.clip(k_cal, 0.1, 3.0))
            k_note = f"k = {vn(k, 2)} hiệu chuẩn trên {vn(n_obs)} quan sát (R² {vn(r2, 2)})"
    except Exception as exc:  # noqa: BLE001
        k_note = f"không hiệu chuẩn được ({exc}), dùng k = 0,6"

try:
    m = compute_symbol_metrics(storage, symbol, spread_cal)
except Exception as exc:  # noqa: BLE001
    st.error(f"Không tính được chỉ số cho {symbol}: {exc}")
    st.stop()
if not m.last_price or np.isnan(m.adv) or m.adv <= 0:
    st.error(f"{symbol} chưa đủ dữ liệu ngày để tính khối lượng bình quân. Chạy `python scripts/fetch_history.py`.")
    st.stop()

board = boards.get(symbol, "HOSE")
qty = order_value / m.last_price
est = estimate_cost(qty, m.adv, m.sigma_daily, m.half_spread_bps, k)
rec_start, rec_end, rec_text = recommend_horizon(est.participation_of_adv)
rec_sentence = (f"Lệnh này {rec_text}" if rec_text.startswith("cần") else
                "Chưa đủ dữ liệu để gợi ý khung giờ" if rec_text == "không xác định" else f"Nên {rec_text}")
basket = basket_table(str(DB_PATH), order_value, k, spread_cal.to_json())
ranked = (basket.dropna(subset=["total_cost_bps"]).reset_index(drop=True)
          if "total_cost_bps" in basket else pd.DataFrame())
pos = ranked.index[ranked["symbol"] == symbol] if not ranked.empty else []
rank_share = (pos[0] + 0.5) / len(ranked) if len(pos) else float("nan")
color, tier_label = tier_color(rank_share)

# giá tham chiếu = giá đóng cửa phiên trước phiên của giá hiện tại; trần/sàn theo biên độ sàn
daily = storage.load_daily(symbol)
book = storage.load_latest_quote(symbol)
cur_date = str(book["trading_date"].iloc[0]) if not book.empty else (str(daily["trading_date"].iloc[-1]) if not daily.empty else "")
prev = daily[daily["trading_date"].astype(str) < cur_date] if cur_date else daily.iloc[:-1]
ref = float(prev["close"].iloc[-1]) if not prev.empty else float("nan")
band = 0.10 if "HNX" in board.upper() else 0.07
tk = tick_size(ref, board) if np.isfinite(ref) else 10.0
ceil_px = np.floor(ref * (1 + band) / tk) * tk if np.isfinite(ref) else float("nan")
floor_px = np.ceil(ref * (1 - band) / tk) * tk if np.isfinite(ref) else float("nan")


def px_color(p: float) -> str:
    if p is None or not np.isfinite(p) or not np.isfinite(ref):
        return INK
    if p >= ceil_px:
        return CEIL
    if p <= floor_px:
        return FLOOR
    return UP if p > ref else DOWN if p < ref else REF


def kd(p: float) -> str:
    """Giá theo nghìn đồng, như bảng giá."""
    return vn(p / 1000, 2) if p is not None and np.isfinite(p) else "—"


chg = m.last_price - ref if np.isfinite(ref) else float("nan")
chg_pct = chg / ref * 100 if np.isfinite(ref) and ref else float("nan")
sp_src = {"quote": f"sổ lệnh {m.n_quote_days} phiên", "est": "ước lượng từ nến"}.get(m.spread_source, "chưa có")

symbar_slot.markdown(f"""
<div class="symbar">
  <div class="sym"><span class="code">{symbol}</span><span class="tagx">{board}</span>
    <span class="tagx">{universe_src.get(symbol, '')}</span></div>
  <div class="px"><span class="p" style="color:{px_color(m.last_price)}">{kd(m.last_price)}</span>
    <span class="c" style="color:{px_color(m.last_price)}">{'+' if chg > 0 else ''}{kd(chg)} ({'+' if chg_pct > 0 else ''}{vn(chg_pct, 2)}%)</span></div>
  <div class="kv">
    <div>Tham chiếu<b style="color:{REF}">{kd(ref)}</b></div>
    <div>Trần<b style="color:{CEIL}">{kd(ceil_px)}</b></div>
    <div>Sàn<b style="color:{FLOOR}">{kd(floor_px)}</b></div>
    <div>KL bình quân<b>{vn(m.adv)}</b></div>
    <div>GTGD bình quân<b>{vn(m.adv_value / 1e9, 1)} tỷ</b></div>
    <div>Biến động ngày<b>{vn(m.sigma_daily * 100, 2)}%</b></div>
    <div>Spread<b>{vn(m.spread_bps, 1)} bps</b></div>
  </div>
</div>""", unsafe_allow_html=True)

# ================================================================ cột giữa: chi phí ước tính
with c_cost:
    with st.container(border=True, key="p_cost"):
        panel_head("Chi phí ước tính", f"{k_note}, spread {sp_src}")
        rank_txt = f"Rẻ thứ {pos[0] + 1}/{len(ranked)} mã trong rổ" if len(pos) else ""
        st.markdown(f"""
<div class="order-line"><b style="color:{UP if side_key == 'buy' else DOWN}">{side}</b> <b>{symbol}</b> {vn(order_bn, 1)} tỷ đồng,
  khoảng {vn(round(qty, -2))} cổ phiếu ở giá {kd(m.last_price)}</div>
<div class="cost">
  <div><div class="num" style="color:{color}">{vn(est.total_bps, 1)}<small>bps</small></div>
    <div class="vnd">tương đương {money(est.total_value_cost(m.last_price))} chi phí ẩn</div></div>
  <div><span class="chip" style="background:{color}1A;color:{color}">{tier_label}</span>
    <div class="rank">{rank_txt}</div></div>
</div>""", unsafe_allow_html=True)

        hs_, im_ = (est.half_spread_bps or 0), (est.impact_bps or 0)
        sh = hs_ / (hs_ + im_) * 100 if (hs_ + im_) > 0 else 50
        st.markdown(f"""
<div class="split"><div style="width:{sh:.1f}%;background:{ACCENT}"></div><div style="width:{100 - sh:.1f}%;background:{REF}"></div></div>
<div class="split-legend"><span><i style="background:{ACCENT}"></i>Nửa spread <b>{vn(hs_, 1)} bps</b></span>
<span><i style="background:{REF}"></i>Tác động thị trường <b>{vn(im_, 1)} bps</b></span></div>
<div class="grid4">
  <div><b>{vn(est.participation_of_adv * 100, 2)}%</b>Lệnh / KL ngày</div>
  <div><b>{liquidity_tier(est.participation_of_adv).split(' (')[0].capitalize()}</b>Quy mô lệnh</div>
  <div><b>{rec_start}–{rec_end}</b>Khung giờ gợi ý</div>
  <div><b>{vn(round(qty, -2))}</b>Cổ phiếu cần khớp</div>
</div>""", unsafe_allow_html=True)

        if not ranked.empty:
            rs = ranked.assign(share=(ranked.index + 0.5) / len(ranked))
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=rs["total_cost_bps"], y=[0] * len(rs), mode="markers",
                                     marker=dict(size=8, color=DOT, line=dict(width=0)),
                                     text=rs["symbol"], hovertemplate="%{text}: %{x:.1f} bps<extra></extra>"))
            sel = rs[rs["symbol"] == symbol]
            if not sel.empty:
                fig.add_trace(go.Scatter(x=sel["total_cost_bps"], y=[0], mode="markers+text", text=[symbol],
                                         textposition="top center", textfont=dict(size=11.5, color=INK, family=DISPLAY),
                                         marker=dict(size=13, color=color, line=dict(width=2, color=SURF)), hoverinfo="skip"))
            lo, hi = float(rs["total_cost_bps"].min()), float(rs["total_cost_bps"].max())
            tv = [v for v in (5, 10, 20, 50, 100, 200, 500, 1000) if lo * 0.8 <= v <= hi * 1.25]
            plot_layout(fig, height=84, showlegend=False)
            fig.update_layout(margin=dict(l=2, r=2, t=26, b=40))
            fig.update_yaxes(visible=False, range=[-1, 1.6])
            fig.update_xaxes(type="log", showgrid=False, ticks="outside", tickcolor=LINE, tickvals=tv,
                             ticktext=[vn(v) for v in tv], minor=dict(ticks="", showgrid=False),
                             title=dict(text="cùng lệnh này ở từng mã trong rổ (bps, thang log)",
                                        font=dict(size=11, color=MUTED), standoff=12))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

        bk = latest_book_cost(storage, symbol, side_key, qty)
        warn = bk is not None and bk["result"].unfilled_qty > 0
        st.markdown(f'<div class="note{" warn" if warn else ""}"><b>{rec_sentence}</b> ({rec_start}–{rec_end}).'
                    + (' Sổ lệnh đang hiển thị không đủ cho cả lệnh; nên chia lệnh theo lịch ở tab bên dưới.' if warn else '')
                    + '</div>', unsafe_allow_html=True)

# ================================================================ cột phải: sổ lệnh 3 mức giá + khớp ngay
with c_book:
    with st.container(border=True, key="p_book"):
        bts = f"{pd.to_datetime(book['ts'].iloc[0]):%H:%M:%S %d/%m}" if not book.empty else ""
        panel_head("Sổ lệnh", bts or "chưa có dữ liệu")
        if book.empty:
            st.markdown('<div class="sub">Mã này chưa có sổ lệnh. Dữ liệu sẽ có sau phiên thu realtime đầu tiên.</div>',
                        unsafe_allow_html=True)
        else:
            r0 = book.iloc[0]
            levels = [i for i in range(1, 11) if f"bid_px{i}" in book and (pd.notna(r0.get(f"bid_px{i}")) or pd.notna(r0.get(f"ask_px{i}")))][:5]
            vols = [float(r0.get(f"{s}_vol{i}") or 0) for i in levels for s in ("bid", "ask")]
            vmax = max(vols) if vols and max(vols) > 0 else 1
            rows = ""
            for i in levels:
                bp, bv = r0.get(f"bid_px{i}"), r0.get(f"bid_vol{i}")
                ap, av = r0.get(f"ask_px{i}"), r0.get(f"ask_vol{i}")
                bw = (float(bv or 0) / vmax) * 100
                aw = (float(av or 0) / vmax) * 100
                rows += (f'<tr><td class="bidv" style="--w:{bw:.0f}%">{vn(bv) if pd.notna(bv) else ""}</td>'
                         f'<td class="p" style="color:{px_color(bp)}">{kd(bp) if pd.notna(bp) else ""}</td>'
                         f'<td class="p" style="color:{px_color(ap)}">{kd(ap) if pd.notna(ap) else ""}</td>'
                         f'<td class="askv" style="--w:{aw:.0f}%">{vn(av) if pd.notna(av) else ""}</td></tr>')
            st.markdown(f'<table class="book"><tr><th>KL mua</th><th>Giá mua</th><th>Giá bán</th><th>KL bán</th></tr>'
                        f'{rows}</table>', unsafe_allow_html=True)
            if bk is not None:
                r = bk["result"]
                st.markdown(f"""
<div class="sub" style="margin-top:14px"><b style="color:{INK}">Nếu {side.lower()} ngay toàn bộ lệnh</b></div>
<div class="kvl">
  <span>Khớp được</span><b>{vn(r.fill_ratio * 100)}%</b>
  <span>Giá bình quân</span><b>{kd(r.avg_price)}</b>
  <span>Lệch so với giá giữa</span><b style="color:{DOWN if r.cost_bps > 0 else INK}">{bps(r.cost_bps)}</b>
  <span>Còn thiếu</span><b>{vn(r.unfilled_qty)} cp</b>
</div>
<div class="sub">Giá theo nghìn đồng. HOSE công bố 3 mức giá mỗi bên, HNX nhiều hơn.</div>""", unsafe_allow_html=True)

profile = profile_for(storage, symbol)
sched = pd.DataFrame()
# ================================================================ các tab chi tiết
with st.container(border=True, key="p_tabs"):
    t_sched, t_liq, t_rank, t_valid, t_method = st.tabs([
        "Lịch chia lệnh", "Thanh khoản trong ngày", f"So sánh {len(ranked) if not ranked.empty else len(symbols)} mã",
        "Kiểm chứng", "Phương pháp"])
    with t_sched:
        st.markdown(f'<p class="chart-sub">Rải {vn(qty)} cổ phiếu {symbol} theo nhịp khối lượng quen thuộc của mã này, '
                    f'trong khung {start_bin}–{end_bin}.</p>', unsafe_allow_html=True)
        if profile.empty:
            st.info("Cần ít nhất 3 phiên nến 1 phút để dựng hồ sơ khối lượng. Chạy `python scripts/fetch_history.py`.")
        else:
            sched = vwap_schedule(round(qty / 100) * 100 or 100, profile, start_bin, end_bin)
            req = required_participation(qty, profile, start_bin, end_bin)
            pov = pov_schedule(qty, profile, participation, start_bin, end_bin)
            a, b = st.columns([2.3, 1], gap="large")
            with a:
                fig = go.Figure()
                fig.add_bar(x=sched["bin"], y=sched["qty"], name="Lệnh con theo lịch VWAP", marker_color=ACCENT,
                            marker_line_width=0, hovertemplate="%{x}: %{y:,.0f} cổ phiếu<extra></extra>")
                fig.add_scatter(x=profile["bin"], y=profile["mean_volume"], name="Khối lượng thị trường bình quân",
                                yaxis="y2", mode="lines", line=dict(color=MUTED, width=1.5, dash="dot"))
                plot_layout(fig, height=360, bargap=0.35)
                fig.update_layout(yaxis=dict(title=dict(text="cổ phiếu", font=dict(color=MUTED, size=12)),
                                             rangemode="tozero", tickformat="~s"),
                                  yaxis2=dict(overlaying="y", side="right", showgrid=False, rangemode="tozero",
                                              tickformat=".2s", tickfont=dict(color=MUTED),
                                              title=dict(text="khối lượng thị trường", font=dict(color=MUTED, size=12))),
                                  legend=dict(y=1.04, yanchor="bottom"), margin=dict(l=4, r=56, t=16, b=8))
                fig.update_xaxes(type="category", tickangle=0)
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            with b:
                over = req > participation
                st.markdown(f'<div class="big-stat"><div class="v" style="color:{AMBER if over else INK}">{vn(req * 100, 1)}%</div>'
                            f'<div class="l">khối lượng thị trường cần chiếm để hoàn tất trong {start_bin}–{end_bin}</div></div>',
                            unsafe_allow_html=True)
                if over:
                    left = float(pov["remaining"].iloc[-1]) if not pov.empty else qty
                    st.markdown(f'<div class="note warn">Với giới hạn {vn(participation * 100)}% mỗi khung, hết giờ còn khoảng '
                                f'<b>{vn(left)}</b> cổ phiếu chưa thực hiện. Nên kéo sang phiên sau hoặc giao dịch thỏa thuận.</div>',
                                unsafe_allow_html=True)
                else:
                    st.markdown(f'<div class="note">Giới hạn {vn(participation * 100)}% mỗi khung đủ để hoàn tất trong '
                                f'{start_bin}–{end_bin}.</div>', unsafe_allow_html=True)
                show = sched.assign(share=sched["share"] * 100)[["bin", "share", "qty"]]
                st.dataframe(show, hide_index=True, width="stretch", height=260, column_config={
                    "bin": st.column_config.TextColumn("Khung"),
                    "share": st.column_config.NumberColumn("% khối lượng", format="%.1f%%"),
                    "qty": st.column_config.NumberColumn("Cổ phiếu", format="localized")})

    with t_liq:
        a, b = st.columns([1.35, 1], gap="large")
        with a:
            hm = spread_heatmap(storage, symbol)
            if hm.empty:
                st.info("Chưa có sổ lệnh của mã này. Bản đồ spread sẽ hiện sau phiên thu realtime đầu tiên.")
            else:
                st.markdown(f'<p class="chart-title">Spread theo khung 15 phút</p>'
                            f'<p class="chart-sub">mỗi hàng là một phiên, màu càng {"đậm" if MODE == "light" else "sáng"} spread càng rộng (bps)</p>',
                            unsafe_allow_html=True)
                zmax = float(np.nanpercentile(hm.values, 95)) if np.isfinite(hm.values).any() else None
                fig = go.Figure(go.Heatmap(z=hm.values, x=list(hm.columns), y=[f"{pd.Timestamp(d):%d/%m}" for d in hm.index],
                                           zmin=float(np.nanmin(hm.values)) if zmax else None, zmax=zmax,
                                           colorscale=[[0, SCALE[0]], [0.5, SCALE[1]], [1, SCALE[2]]],
                                           xgap=2, ygap=2, colorbar=dict(thickness=8, outlinewidth=0,
                                                                         tickfont=dict(color=MUTED, size=11)),
                                           hovertemplate="%{y} %{x}: %{z:.1f} bps<extra></extra>"))
                plot_layout(fig, height=max(240, 30 * len(hm) + 90))
                fig.update_layout(margin=dict(l=4, r=4, t=8, b=8))
                fig.update_xaxes(showgrid=False, type="category", tickangle=0,
                                 tickvals=[c for c in hm.columns if str(c).endswith(":00")])
                fig.update_yaxes(showgrid=False, type="category", autorange="reversed")
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        with b:
            if not profile.empty:
                st.markdown('<p class="chart-title">Tỷ trọng khối lượng trong ngày</p>'
                            '<p class="chart-sub">% khối lượng ngày, median các phiên gần đây</p>', unsafe_allow_html=True)
                peak = profile["share"].idxmax()
                cols = [AMBER if i == peak else DOT for i in profile.index]
                fig = go.Figure(go.Bar(x=profile["bin"], y=profile["share"] * 100, marker_color=cols, marker_line_width=0,
                                       hovertemplate="%{x}: %{y:.1f}%<extra></extra>"))
                plot_layout(fig, height=290, bargap=0.3)
                fig.update_layout(margin=dict(l=4, r=4, t=8, b=8))
                fig.update_xaxes(type="category", tickangle=0, tickvals=[x for x in profile["bin"] if x.endswith(":00")])
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
                st.caption(f"Khung đậm nhất: {profile.loc[peak, 'bin']}. Khung 14:30 gồm khớp lệnh ATC; "
                           "spread chỉ tính trong khớp lệnh liên tục.")

    with t_rank:
        st.markdown(f'<p class="chart-sub">Cùng lệnh {side.lower()} {vn(order_bn, 1)} tỷ đồng đặt vào từng mã, '
                    f'xếp từ rẻ đến đắt. Đang dùng {k_note}.</p>', unsafe_allow_html=True)
        if ranked.empty:
            st.info("Chưa có mã nào đủ dữ liệu để so sánh.")
        else:
            view = ranked[["symbol", "last_price", "adv_value_bn", "q_over_adv_pct", "spread_bps", "spread_source",
                           "half_spread_bps", "impact_bps", "total_cost_bps"]].copy()
            view.insert(1, "board", view["symbol"].map(boards))
            st.dataframe(view, hide_index=True, width="stretch", height=480, column_config={
                "symbol": st.column_config.TextColumn("Mã"),
                "board": st.column_config.TextColumn("Sàn"),
                "last_price": st.column_config.NumberColumn("Giá", format="localized"),
                "adv_value_bn": st.column_config.NumberColumn("GTGD bình quân (tỷ)", format="%.1f"),
                "q_over_adv_pct": st.column_config.NumberColumn("Lệnh / KL ngày", format="%.2f%%"),
                "spread_bps": st.column_config.NumberColumn("Spread (bps)", format="%.1f"),
                "spread_source": st.column_config.TextColumn("Nguồn spread"),
                "half_spread_bps": st.column_config.NumberColumn("Nửa spread", format="%.1f"),
                "impact_bps": st.column_config.NumberColumn("Tác động", format="%.1f"),
                "total_cost_bps": st.column_config.ProgressColumn(
                    "Tổng chi phí (bps)", format="%.1f", min_value=0, max_value=float(ranked["total_cost_bps"].max()))})

    with t_valid:
        v1, v2, v3 = st.tabs(["Spread ước lượng và thật", "Mô phỏng một phiên", "Kiểm tra ngoài mẫu"])
        with v1:
            pairs = paired_observations(storage)
            if pairs.empty:
                st.info("Chưa có phiên nào đủ sổ lệnh (từ 300 bản ghi mỗi mã trong khớp lệnh liên tục).")
            else:
                acc = accuracy_table(pairs)
                main = acc.iloc[0]
                a, b = st.columns([1, 2], gap="large")
                with a:
                    st.markdown(f'<div class="big-stat"><div class="v">{vn(main["MAE bps"], 2)} bps</div>'
                                f'<div class="l">sai số trung bình của spread ước lượng trên {vn(len(pairs))} cặp mã × phiên, '
                                f'tương quan thứ hạng {vn(main.iloc[-1], 2)}</div></div>', unsafe_allow_html=True)
                    compact = acc.iloc[:, [0, 2, -1]].copy()
                    compact.columns = ["Cách ước lượng", "Sai số (bps)", "Spearman"]
                    compact["Cách ước lượng"] = compact["Cách ước lượng"].str.replace("Ước lượng dùng trong app = ", "App: ")
                    st.dataframe(compact.round(2), hide_index=True, width="stretch")
                with b:
                    fig = go.Figure(go.Scatter(x=pairs["real_bps"], y=pairs["est_bps"], mode="markers",
                                               marker=dict(color=ACCENT, size=6, opacity=0.55, line=dict(width=0)),
                                               text=pairs["symbol"] + " " + pairs["trading_date"].astype(str),
                                               hovertemplate="%{text}<br>thật %{x:.1f}, ước lượng %{y:.1f} bps<extra></extra>"))
                    mx = float(max(pairs["real_bps"].max(), pairs["est_bps"].max()))
                    fig.add_shape(type="line", x0=0, y0=0, x1=mx, y1=mx, line=dict(dash="dot", color=MUTED, width=1))
                    st.markdown('<p class="chart-title">Mỗi điểm là một mã trong một phiên</p>'
                                '<p class="chart-sub">nằm trên đường chéo là ước lượng đúng bằng spread thật</p>',
                                unsafe_allow_html=True)
                    plot_layout(fig, height=380)
                    fig.update_layout(margin=dict(l=4, r=4, t=8, b=8))
                    fig.update_xaxes(title=dict(text="spread thật (bps)", font=dict(color=MUTED)))
                    fig.update_yaxes(title=dict(text="spread ước lượng (bps)", font=dict(color=MUTED)))
                    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        with v2:
            dates = sorted(storage.load_bars(symbol)["trading_date"].unique().tolist()) if not sched.empty else []
            if not dates:
                st.info("Cần nến 1 phút và lịch chia lệnh để mô phỏng.")
            else:
                d = st.selectbox("Phiên", dates, index=len(dates) - 1)
                day = storage.load_bars(symbol, d, d)
                tr = storage.load_trades(symbol, d, d)
                src = tr if len(tr) > 50 else day
                hs = m.half_spread_bps if np.isfinite(m.half_spread_bps) else 0
                res = simulate_execution(sched, src, side_key, max_participation=participation, taker_cost_bps=hs)
                lump = sched.copy()
                lump["qty"] = 0.0
                lump.loc[lump.index[0], "qty"] = float(sched["qty"].sum())
                res_l = simulate_execution(lump, src, side_key, max_participation=participation, taker_cost_bps=hs)
                c1, c2, c3 = st.columns(3)
                c1.metric("Rải theo lịch, lệch so với VWAP ngày", bps(res.slippage_vs_vwap_bps))
                c2.metric("Dồn lệnh đầu phiên, lệch so với VWAP ngày", bps(res_l.slippage_vs_vwap_bps))
                c3.metric("Rải theo lịch, khớp được", f"{vn(res.fill_ratio * 100)}%")
                st.caption(f"Dữ liệu {'khớp lệnh realtime' if src is tr else 'nến 1 phút'} phiên {d}. Giả định khớp tại VWAP "
                           "của từng khung cộng nửa spread, không vượt giới hạn tham gia.")
        with v3:
            st.markdown('<p class="chart-sub">Ước lượng tham số trên các phiên đầu, đánh giá trên các phiên sau. '
                        'Chạy cho cả rổ mất khoảng một phút.</p>', unsafe_allow_html=True)
            if st.button("Chạy kiểm tra cho cả rổ", type="primary"):
                with st.spinner("Đang chạy kiểm tra ngoài mẫu…"):
                    _, obs = calibrate(storage, symbols)
                    wf = walk_forward_k(obs)
                    if wf:
                        a, b, c = st.columns(3)
                        a.metric("k huấn luyện", vn(wf.k_train, 2), help=f"{len(wf.train_dates)} phiên đầu")
                        b.metric("Sai số ngoài mẫu, k hiệu chuẩn", bps(wf.mae_calibrated))
                        c.metric("Sai số ngoài mẫu, k = 0,6", bps(wf.mae_default))
                    rows = []
                    for s in symbols:
                        t = schedule_value_test(storage, s)
                        if not t.empty:
                            x = summarize_schedule_test(t)
                            x["symbol"] = s
                            rows.append(x)
                    if rows:
                        sv = pd.DataFrame(rows).sort_values("lumped_abs_mean_bps")
                        better = int((sv.scheduled_abs_mean_bps < sv.lumped_abs_mean_bps).sum())
                        st.markdown(f'<p class="chart-title">Rải theo lịch lệch ít hơn dồn lệnh ở {better}/{len(sv)} mã</p>'
                                    '<p class="chart-sub">độ lệch tuyệt đối so với VWAP ngày, lệnh bằng 2% khối lượng ngày (bps)</p>',
                                    unsafe_allow_html=True)
                        fig = go.Figure()
                        fig.add_bar(x=sv["symbol"], y=sv["lumped_abs_mean_bps"], name="Dồn lệnh đầu phiên",
                                    marker_color=DOT, marker_line_width=0)
                        fig.add_bar(x=sv["symbol"], y=sv["scheduled_abs_mean_bps"], name="Rải theo lịch VWAP",
                                    marker_color=ACCENT, marker_line_width=0)
                        plot_layout(fig, height=360, barmode="overlay", bargap=0.25)
                        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

    with t_method:
        st.markdown(f"""
<div class="method">

**Chi phí kỳ vọng = nửa spread + tác động thị trường**, tính bằng bps (1 bps = 0,01% giá trị lệnh).

- **Spread** = (giá chào bán tốt nhất − giá chào mua tốt nhất) / giá giữa × 10.000, trung bình theo thời gian trong khớp lệnh
  liên tục. Mã chưa đủ sổ lệnh dùng ước lượng từ nến 1 phút: max(1 bước giá, Abdi & Ranaldo 2017), nhân hệ số hiệu chỉnh.
- **Tác động thị trường** (Almgren và cộng sự, 2005) = k × biến động ngày × √(khối lượng lệnh / khối lượng bình quân ngày)
  × 10.000. Đang dùng {k_note}.
- **Lịch VWAP** chia lệnh theo tỷ trọng khối lượng median của từng khung 15 phút. **Giới hạn tham gia** chặn mỗi lệnh con
  không vượt tỷ lệ đã chọn của khối lượng thị trường.
- **Quy mô lệnh** (Kissell, 2013): dưới 1% khối lượng ngày là nhỏ, 1–5% vừa, 5–20% lớn, trên 20% rất lớn.
- **Màu** theo quy ước bảng giá: một phần ba rẻ nhất rổ màu xanh, giữa màu vàng, một phần ba đắt nhất màu đỏ.

**Giới hạn:** HOSE chỉ công bố 3 mức giá nên chỉ đo được thanh khoản nhìn thấy; lệnh ẩn, thỏa thuận và lô lẻ nằm ngoài mô hình.
Spread ước lượng từ nến có sai số lớn hơn ở mã ít giao dịch. Mô phỏng dùng dữ liệu quá khứ, không gồm phản ứng của thị trường
với chính lệnh của bạn.

</div>""", unsafe_allow_html=True)

st.markdown(f'<div class="foot"><span>Dữ liệu SSI FastConnect API. Công cụ phân tích phục vụ học tập, không phải khuyến nghị '
            f'đầu tư và không đặt lệnh thật.</span><span>Cập nhật {now:%H:%M, %d/%m/%Y}</span></div>',
            unsafe_allow_html=True)
