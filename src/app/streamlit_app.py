"""TCA-VN — giao diện ước lượng chi phí thực thi & lịch chia lệnh.

Chạy từ thư mục gốc dự án:  streamlit run src/app/streamlit_app.py
Bố cục theo kiểu màn hình giao dịch của các công ty chứng khoán VN: thanh trạng thái, dòng thông tin mã,
ba cột (phiếu lệnh | chi phí ước tính | sổ lệnh 3 mức giá) và các tab chi tiết.
Quy ước bảng giá: giá theo nghìn đồng, tô màu theo giá tham chiếu (xanh tăng, đỏ giảm, vàng tham chiếu,
tím trần, xanh lơ sàn); giá trị giao dịch theo tỷ đồng. Giao diện sáng cố định.
"""
from __future__ import annotations

import sys
import time
from datetime import date as _date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

SRC = Path(__file__).resolve().parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
from plotly.subplots import make_subplots  # noqa: E402
import streamlit as st  # noqa: E402

from analytics.calibration import calibrate  # noqa: E402
from analytics.evaluation import schedule_value_test, summarize_schedule_test, walk_forward_k  # noqa: E402
from analytics.live import build_snapshot, fetch_prev_close_rest, fetch_session_bars_rest  # noqa: E402
from analytics.metrics import compute_symbol_metrics, latest_book_cost, profile_for  # noqa: E402
from analytics.ranking import cost_to_trade_table, spread_heatmap  # noqa: E402
from analytics.spread_model import (SpreadCalibration, _liquidity_values, accuracy_table,  # noqa: E402
                                   in_universe, load_boards, out_of_sample_spread, paired_observations,
                                   refresh_spread_daily_if_stale)
from data.live_feed import LiveFeed  # noqa: E402
from data.status import collector_state  # noqa: E402
from data.storage import Storage  # noqa: E402
from finance.impact import (DEFAULT_K, RISK_AVERSION, estimate_cost, liquidity_tier,  # noqa: E402
                            optimal_participation, participation_tradeoff)
from finance.schedule import (LOT, SESSION_END, build_horizon, horizon_schedule,  # noqa: E402
                              participation_breaches, pov_schedule, recommend_horizon, required_participation,
                              round_order_qty, sessions_needed, vwap_schedule)
from finance.simulate import simulate_execution  # noqa: E402
from finance.spread_estimators import tick_size  # noqa: E402
from finance.volume_profile import session_bins  # noqa: E402
from ssi_api.config import SPREAD_CAL_PATH, TOKEN_PATH, VN_TZ, get_settings  # noqa: E402

st.set_page_config(page_title="Ước lượng chi phí thực thi và lập lịch chia lệnh cho lệnh lớn trên thị trường chứng khoán Việt Nam", page_icon=":material/candlestick_chart:",
                   layout="wide", initial_sidebar_state="collapsed")

# ================================================================ bảng màu (nền sáng, quy ước bảng giá VN)
BG, SURF, RAISE, LINE, INK, MUTED = "#F2F4F6", "#FFFFFF", "#F6F8F9", "#DFE4E8", "#121A21", "#5E6B75"
ACCENT = "#1E5BB8"
NAVY = "#0D2E6E"                       # màu thương hiệu ở đầu trang (xanh navy kiểu các sở giao dịch)                     # màu thao tác/biểu đồ (xanh dương đậm, tách biệt với xanh lơ "sàn")
UP, DOWN, REF, CEIL, FLOOR = "#0E9F6E", "#D93B4B", "#B7860B", "#8E44D9", "#0A93B8"
GREEN, AMBER, RED = UP, REF, DOWN      # thang chi phí: rẻ / trung bình / đắt
DOT = "#C3CBD1"
SCALE = ["#FFFFFF", "#9DB9E3", ACCENT]
DISPLAY = "'Space Grotesk', 'Be Vietnam Pro', sans-serif"
BODY = "'Be Vietnam Pro', sans-serif"
MODE = "light"

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@400;500;600;700;800&family=Space+Grotesk:wght@500;600;700&display=swap');
.block-container {{ padding-top: 0.8rem; padding-bottom: 2rem; max-width: 1440px; }}
[data-testid="stSidebar"], [data-testid="collapsedControl"] {{ display: none; }}
[data-testid="stVerticalBlock"] {{ gap: 0.6rem; }}

/* thanh trên cùng */
.appbar {{ background:transparent; border:none; padding:10px 20px 6px 20px; margin-bottom:4px; text-align:center; }}
.logo {{ font-family:{BODY}; font-weight:800; font-size:25px; line-height:1.25; color:{NAVY};
        text-transform:uppercase; letter-spacing:0.01em; text-wrap:balance; max-width:1100px; margin:0 auto; }}
.appbar .abbr {{ font-family:{BODY}; font-weight:600; font-size:15px; margin-top:3px; color:{MUTED}; }}
.appbar .abbr .b {{ color:{ACCENT}; }}
.appbar .abbr .r {{ color:{DOWN}; }}
.appbar .nav {{ font-size:13px; color:{MUTED}; margin-top:6px; }}
@media (max-width: 900px) {{ .logo {{ font-size:19px; }} .appbar .abbr {{ font-size:13.5px; }} }}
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
.live-strip {{ font-size:12.5px; color:{MUTED}; background:{RAISE}; border:1px solid {LINE}; border-radius:4px;
  padding:6px 10px; margin:6px 0 2px 0; line-height:1.5; }}
.live-strip b {{ color:{INK}; font-weight:600; }}
.live-strip.warn {{ border-color:{REF}66; background:#FBF6EA; }}
.note.warn {{ border-left-color:{REF}; background:#FBF6EA; }}
.ways {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; margin:8px 0 4px 0; }}
.way {{ border:1px solid {LINE}; border-top:4px solid {ACCENT}; border-radius:6px; padding:10px 14px; background:{SURF};
        font-size:13px; line-height:1.55; color:{INK}; }}
.way.alt {{ border-top-color:{DOT}; }}
.way h4 {{ margin:0 0 4px 0; font-size:14px; font-weight:600; color:{INK}; }}
.way .fit {{ color:{MUTED}; font-size:12.5px; margin-top:4px; }}
@media (max-width: 900px) {{ .ways {{ grid-template-columns:1fr; }} }}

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
BOOK_FRESH_SECONDS = 120   # sổ lệnh cũ hơn ngưỡng này được gắn nhãn "ảnh chụp lịch sử"
settings = get_settings()
DB_PATH = settings.db_path
if not DB_PATH.exists():
    st.error("Chưa có dữ liệu. Chạy `python scripts/load_snapshot.py` để tải bộ dữ liệu SSI đã thu "
             "(không cần tài khoản SSI), rồi mở lại trang này. Xem mục *Cài đặt* trong README.")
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
def basket_table(db_path: str, order_value: float, k: float, cal_json: str, universe_path: str) -> pd.DataFrame:
    stg = Storage(db_path)
    return cost_to_trade_table(stg, in_universe(stg.symbols(), Path(universe_path)), order_value, k,
                               SpreadCalibration.load(SPREAD_CAL_PATH))


@st.cache_data(ttl=3600, show_spinner="Đang kiểm định spread ngoài mẫu…")
def spread_oos(db_path: str, universe_path: str) -> pd.DataFrame:
    stg = Storage(db_path)
    syms = in_universe(stg.symbols(), Path(universe_path))
    pairs = paired_observations(stg)
    if pairs.empty:
        return pd.DataFrame()
    return out_of_sample_spread(pairs[pairs["symbol"].isin(syms)], _liquidity_values(stg, syms))


storage = get_storage(str(DB_PATH))
try:
    refresh_spreads(str(DB_PATH), str(settings.universe_path))
except Exception as exc:  # noqa: BLE001
    st.warning(f"Chưa cập nhật được spread: {exc}")
status = storage.status()
spread_cal = SpreadCalibration.load(SPREAD_CAL_PATH)
symbols = in_universe(storage.symbols(), settings.universe_path)   # chỉ rổ đã chốt (124 mã)
boards = load_boards(settings.universe_path)
try:
    import json as _json
    universe_src = {s: str(v.get("source") or "") for s, v in
                    _json.loads(Path(settings.universe_path).read_text(encoding="utf-8")).get("info", {}).items()}
except (OSError, ValueError):
    universe_src = {}
if not symbols:
    st.error("Cơ sở dữ liệu chưa có mã nào. Chạy `python scripts/load_snapshot.py --force` để tải lại bộ dữ liệu.")
    st.stop()


# ================================================================ kết nối realtime (REST SSI, không cần OTP)
TZ = ZoneInfo(VN_TZ)


@st.cache_resource(show_spinner=False)
def ssi_auth():
    from ssi_api.client import login  # noqa: PLC0415
    return login(settings, token_path=TOKEN_PATH)          # dùng lại phiên đã lưu nếu còn hạn


def fresh_auth():
    from ssi_api.client import keep_fresh  # noqa: PLC0415
    try:
        auth = ssi_auth()
        keep_fresh(auth, TOKEN_PATH)
    except Exception:  # noqa: BLE001 — phiên đã lưu hỏng/hết hạn → đăng nhập lại (không OTP)
        ssi_auth.clear()
        auth = ssi_auth()
    return auth


@st.cache_data(ttl=30, show_spinner="Đang lấy dữ liệu phiên từ SSI…")
def rest_bars(symbol: str, day_iso: str, lookback: int) -> pd.DataFrame:
    return fetch_session_bars_rest(fresh_auth(), symbol, _date.fromisoformat(day_iso), lookback)


@st.cache_data(ttl=3600, show_spinner=False)
def rest_prev_close(symbol: str, session_date: str) -> float:
    return fetch_prev_close_rest(fresh_auth(), symbol, session_date)


_last_bar_day = storage._read("SELECT MAX(trading_date) AS d FROM bars_1m")["d"].iloc[0]


def live_snapshot(symbol: str, board: str, as_of: pd.Timestamp):
    """Luôn phân tích tại thời điểm hiện tại. Dữ liệu phiên: lấy từ SSI (phiên đang diễn ra, ngoài giờ là phiên gần
    nhất); không có API key hoặc không kết nối được thì dùng phiên gần nhất đã lưu. Trả về (snapshot, lý do dự phòng).
    Lịch sử (ADV, σ, hồ sơ KL, spread nền) chỉ gồm các phiên TRƯỚC phiên được dùng."""
    reason = None
    retry_at = st.session_state.get("ssi_retry_at")
    if settings.has_credentials and retry_at is not None and datetime.now(TZ) < retry_at:
        reason = st.session_state.get("ssi_reason", "không kết nối được SSI")   # vừa lỗi: chờ 60 giây rồi thử lại
    elif settings.has_credentials:
        try:
            bars = rest_bars(symbol, as_of.date().isoformat(), 7)
            if not bars.empty:
                prev = rest_prev_close(symbol, str(bars["trading_date"].iloc[-1]))
                return build_snapshot(symbol, board, as_of, bars, storage.load_bars(symbol), storage.load_daily(symbol),
                                      storage.load_spread_daily(symbol), spread_cal, "ssi", prev), None
            reason = "SSI không trả về nến 1 phút"
        except Exception as exc:  # noqa: BLE001
            reason = f"không kết nối được SSI: {exc}"
            st.session_state["ssi_retry_at"] = datetime.now(TZ) + pd.Timedelta(seconds=60)
            st.session_state["ssi_reason"] = reason
    else:
        reason = "chưa có SSI_API_KEY và SSI_API_SECRET trong .env"
    d = str(_last_bar_day) if _last_bar_day else None
    bars = storage.load_bars(symbol, d, d) if d else pd.DataFrame()
    if bars.empty:
        raise RuntimeError(f"{reason}; bộ dữ liệu cũng chưa có nến 1 phút của {symbol}")
    return build_snapshot(symbol, board, as_of, bars, storage.load_bars(symbol), storage.load_daily(symbol),
                          storage.load_spread_daily(symbol), spread_cal, "db", None), reason



LIVE_REFRESH_S = 3      # giây giữa hai lần cập nhật thanh giá và sổ lệnh từ WebSocket


@st.cache_resource(show_spinner=False)
def live_feed(version: int = 3):        # đổi version khi sửa LiveFeed để không dùng lại đối tượng cũ trong cache
    """Một kết nối WebSocket dùng chung cho mọi phiên trình duyệt (đăng nhập không OTP, cùng phiên với REST)."""
    from ssi_api.client import _sdk  # noqa: PLC0415
    feed = LiveFeed(lambda: _sdk().Stream(fresh_auth()).streaming, cache_path=DB_PATH.parent / "live_cache.db")
    feed.start()
    return feed


feed = live_feed() if settings.has_credentials else None
if feed is not None:
    feed.ensure_alive()
today_iso = datetime.now(TZ).date().isoformat()

# ================================================================ thanh trên cùng: tên sản phẩm, rổ, trạng thái dữ liệu
now = datetime.now(ZoneInfo(VN_TZ))
try:
    _state, live_txt = collector_state(status, now)
except (ValueError, TypeError, KeyError):          # nhật ký lạ không được làm hỏng trang
    _state, live_txt = "none", "Không đọc được trạng thái bộ thu"
live_dot = {"live": UP, "idle": REF, "failed": DOWN}.get(_state, MUTED)
last_q = status["quotes"]["last_ts"] or ""
st.markdown(f"""
<div class="appbar">
  <div class="logo">Ước lượng chi phí thực thi và lập lịch chia lệnh cho lệnh lớn trên thị trường chứng khoán Việt Nam</div>
  <div class="abbr">(<span class="b">TCA</span><span class="r">-VN</span> – <span class="b">Transaction Cost Analysis</span> <span class="r">Vietnam</span>)</div>
  <div class="nav">Dành cho nhà đầu tư cá nhân vốn lớn, môi giới và quỹ nhỏ cần biết chi phí và cách chia lệnh trước khi đặt lệnh<br>Cổ phiếu sàn HOSE và HNX, dữ liệu realtime SSI FastConnect</div>
</div>""", unsafe_allow_html=True)

# ================================================================ lựa chọn mã (phiếu lệnh) — cần trước dòng thông tin mã
default_sym = symbols.index("TCB") if "TCB" in symbols else 0
symbar_slot = st.empty()           # dòng thông tin mã nằm trên ba cột nhưng phụ thuộc mã chọn trong phiếu lệnh
c_ticket, c_cost, c_book = st.columns([0.95, 1.75, 1.05], gap="small")

TICKET_KEYS = ("side", "symbol", "order_bn", "custom_win", "w_start", "w_end", "n_sess", "p_mode", "p_manual")
bins = session_bins() + ["15:00"]


@st.fragment
def ticket_form() -> None:
    """Phiếu lệnh: đổi thông số chỉ chạy lại phần này; bấm "Phân tích" mới tính lại cả trang."""
    st.segmented_control("Chiều lệnh", ["Mua", "Bán"], default="Mua", width="stretch", key="side",
                         label_visibility="collapsed")
    st.selectbox("Mã cổ phiếu", symbols, index=default_sym, key="symbol",
                 format_func=lambda s: f"{s}   {boards.get(s, '')}")
    st.number_input("Giá trị lệnh (tỷ đồng)", min_value=0.1, max_value=500.0, value=2.0, step=0.5, format="%.1f",
                    key="order_bn")
    if st.toggle("Tự chọn khung thời gian", value=False, key="custom_win",
                 help="Tắt: tính từ thời điểm phân tích tới hết phiên, nếu không kịp với giới hạn tham "
                      "gia thì tự kéo sang các phiên sau (tối đa 5). Bật: tự chọn giờ bắt đầu, giờ kết "
                      "thúc và số phiên."):
        c1, c2, c3 = st.columns([1, 1, 0.9])
        c1.selectbox("Từ", session_bins(), index=session_bins().index("13:00"), key="w_start")
        c2.selectbox("Đến", bins[1:], index=len(bins) - 2, key="w_end")
        c3.number_input("Số phiên", min_value=1, max_value=5, value=1, step=1, key="n_sess")
    mode = st.segmented_control(
        "Mục tiêu thực hiện", ["Cân bằng", "Cần xong nhanh", "Tự chọn %"], default="Cân bằng", key="p_mode",
        width="stretch",
        help="Hệ thống tự tính % khối lượng thị trường tối đa mỗi khung 15 phút. Mua càng gắt thì tác động giá càng "
             "lớn, mua càng chậm thì càng lâu xong và giá càng dễ chạy ngược. Cân bằng: tối thiểu chi phí kỳ vọng "
             "+ 1 độ lệch chuẩn rủi ro. Cần xong nhanh: coi rủi ro giá chạy nặng gấp đôi nên mua gắt hơn. "
             "Tự chọn %: tự đặt giới hạn.")
    if mode == "Tự chọn %":
        st.slider("Tối đa % khối lượng thị trường mỗi 15 phút", 5, 50, 20, 5, key="p_manual",
                  help="Giới hạn tham gia (POV): mỗi lệnh con không vượt tỷ lệ này so với khối lượng "
                       "khớp của thị trường trong cùng khung 15 phút.")
    cur = {key: st.session_state.get(key) for key in TICKET_KEYS}
    if "applied" not in st.session_state:          # lần mở đầu tiên: phân tích ngay với thông số mặc định
        st.session_state["applied"] = cur
    if cur != st.session_state["applied"]:
        st.markdown(f'<p class="chart-sub" style="margin:4px 0 2px;color:{AMBER}">Thông số đã thay đổi. Bấm '
                    '<b>Phân tích</b> để cập nhật kết quả.</p>', unsafe_allow_html=True)
    if st.button("Phân tích", key="run_analysis", type="primary", icon=":material/play_arrow:", width="stretch"):
        st.session_state["applied"] = cur
        st.rerun(scope="app")


with c_ticket:
    with st.container(border=True, key="p_ticket"):
        panel_head("Phiếu lệnh giả định")
        ticket_form()

P = st.session_state["applied"]       # thông số của lần bấm "Phân tích" gần nhất (không phải giá trị đang chỉnh)
side = P.get("side") or "Mua"
side_key = "buy" if side == "Mua" else "sell"
symbol = P.get("symbol") if P.get("symbol") in symbols else symbols[default_sym]
order_bn = float(P.get("order_bn") or 2.0)
order_value = order_bn * 1e9
live_on, replay = True, False        # luôn kết hợp dữ liệu realtime, luôn phân tích tại thời điểm hiện tại
as_of = pd.Timestamp(datetime.now(TZ)).floor("s")
start_bin, end_bin = "09:00", "15:00"
custom_win = bool(P.get("custom_win"))
w_start = P.get("w_start") or "13:00"
w_end = P.get("w_end") or SESSION_END
n_sess = int(P.get("n_sess") or 1)
p_mode = P.get("p_mode") or "Cân bằng"
p_manual = float(P.get("p_manual") or 20) / 100

# k cố định theo tài liệu. k hiệu chuẩn chỉ là proxy biến động–khối lượng và ngoài mẫu không dự báo tốt hơn
# (tab Kiểm chứng), nên không còn là lựa chọn trên giao diện.
k, k_note = DEFAULT_K, "k = 0,6 theo tài liệu"
K_LOW, K_HIGH = 0.3, 1.0   # kịch bản thấp/cao của k trong tài liệu (độ nhạy giả định, không phải khoảng tin cậy)
EXTRAP_ADV = 0.20          # trên 20% ADV ("rất lớn", Kissell 2013): cảnh báo mô hình đang ngoại suy

try:
    m = compute_symbol_metrics(storage, symbol, spread_cal)
except Exception as exc:  # noqa: BLE001
    st.error(f"Không tính được chỉ số cho {symbol}: {exc}")
    st.stop()
if not m.last_price or np.isnan(m.adv) or m.adv <= 0:
    st.error(f"{symbol} chưa đủ dữ liệu ngày để tính khối lượng bình quân trong bộ dữ liệu hiện có.")
    st.stop()

board = boards.get(symbol, "HOSE")
snap, live_err, live_fallback = None, None, None
if live_on:
    try:
        snap, live_fallback = live_snapshot(symbol, board, as_of)
        if not (snap.adv and np.isfinite(snap.adv) and snap.last_price and np.isfinite(snap.last_price)):
            raise RuntimeError("chưa đủ dữ liệu lịch sử trước phiên này")
    except Exception as exc:  # noqa: BLE001 — mất kết nối/thiếu dữ liệu → quay về dữ liệu đã lưu, báo rõ
        snap, live_err = None, str(exc)
if feed is not None:
    feed.watch(symbol)                                                  # đăng ký realtime cho mã đang xem
_lt = feed.trade(symbol, today_iso) if feed is not None else None      # lệnh khớp mới nhất qua WebSocket
px = _lt["last_price"] if _lt else (snap.last_price if snap is not None else m.last_price)
qty = round_order_qty(order_value / px)   # Q chuẩn hóa MỘT lần (bội số lô 100), dùng chung mọi nơi
if snap is not None:
    est = estimate_cost(qty, snap.adv_live, snap.sigma_live, snap.half_spread_bps, k)
else:
    est = estimate_cost(qty, m.adv, m.sigma_daily, m.half_spread_bps, k)
# % tham gia: tự tính theo đánh đổi tác động giá – rủi ro thời gian, hoặc người dùng tự đặt
participation, rho_star = p_manual, float("nan")
if p_mode != "Tự chọn %":
    rho_star = optimal_participation(est.participation_of_adv, k, RISK_AVERSION[p_mode])
    if np.isfinite(rho_star):
        participation = rho_star
rec_start, rec_end, rec_text = recommend_horizon(est.participation_of_adv)
rec_sentence = (f"Lệnh này {rec_text}" if rec_text.startswith("cần") else
                "Chưa đủ dữ liệu để gợi ý khung giờ" if rec_text == "không xác định" else f"Nên {rec_text}")
rec_window = f"{rec_start}–{rec_end}"

# Kế hoạch thực thi từ thời điểm phân tích: phiên này (thanh khoản điều chỉnh theo hôm nay) + các phiên sau
plan = None
if snap is not None and not snap.profile.empty:
    scale = 1.0 if snap.next_session else snap.volume_ratio
    s0, frac = snap.start_bin, snap.start_fraction
    if custom_win:
        if snap.next_session or w_start > s0:
            s0, frac = w_start, 1.0
        n_plan, e_plan = n_sess, w_end
        if n_plan == 1 and e_plan <= s0:
            e_plan = SESSION_END
    else:
        n_plan = sessions_needed(qty, snap.profile, s0, participation, frac, scale)
        e_plan = SESSION_END
    hz = horizon_schedule(qty, build_horizon(snap.profile, s0, e_plan, n_plan, frac, scale), participation)
    tot = float(hz["expected_volume"].sum()) if not hz.empty else 0.0
    plan = {"start": s0, "end": e_plan, "n": n_plan, "h": hz, "req": qty / tot if tot > 0 else float("inf"),
            "left": float(hz["pov_remaining"].iloc[-1]) if not hz.empty else qty}
    sess0 = "phiên kế tiếp" if snap.next_session else "phiên này"
    end_txt = "hết phiên" if plan["end"] == SESSION_END else plan["end"]
    if plan["left"] > 0:
        rec_sentence = (f"Với giới hạn {vn(participation * 100)}% mỗi khung, {plan['n']} phiên vẫn còn khoảng "
                        f"{vn(plan['left'])} cổ phiếu chưa thực hiện; nên kéo dài thêm hoặc giao dịch thỏa thuận")
    elif custom_win:
        rec_sentence = (f"Theo khung đã chọn ({plan['n']} phiên, từ {s0} {sess0} đến {end_txt} "
                        f"{'phiên cuối' if plan['n'] > 1 else ''}), cần chiếm khoảng {vn(plan['req'] * 100, 1)}% "
                        "khối lượng thị trường").replace("  ", " ").replace(" )", ")")
    elif plan["n"] == 1:
        rec_sentence = f"Thực hiện từ {s0} {sess0} đến {end_txt}, chiếm khoảng {vn(plan['req'] * 100, 1)}% khối lượng thị trường"
    else:
        rec_sentence = (f"Nên chia {plan['n']} phiên, bắt đầu {s0} {sess0}, chiếm khoảng "
                        f"{vn(plan['req'] * 100, 1)}% khối lượng thị trường")
    rec_window = (f"{s0}–{'14:45' if plan['end'] == SESSION_END else plan['end']}" if plan["n"] == 1
                  else f"{plan['n']} phiên từ {s0}")
basket = basket_table(str(DB_PATH), order_value, k, spread_cal.to_json(), str(settings.universe_path))
ranked = (basket.dropna(subset=["total_cost_bps"]).reset_index(drop=True)
          if "total_cost_bps" in basket else pd.DataFrame())
pos = ranked.index[ranked["symbol"] == symbol] if not ranked.empty else []
rank_share = (pos[0] + 0.5) / len(ranked) if len(pos) else float("nan")
color, tier_label = tier_color(rank_share)

# giá tham chiếu = giá đóng cửa phiên trước phiên của giá hiện tại; trần/sàn theo biên độ sàn
daily = storage.load_daily(symbol)
book = storage.load_latest_quote(symbol)
if feed is not None:                                   # sổ lệnh realtime qua WebSocket nếu đã có trong phiên hôm nay
    _lq = feed.quote_frame(symbol, today_iso)
    if not _lq.empty:
        book = _lq
if snap is not None and replay and snap.source == "db":     # phát lại phiên đã lưu: sổ lệnh tại đúng thời điểm đó
    _bk = storage.load_quote_at(symbol, as_of.isoformat())
    if not _bk.empty and str(_bk["trading_date"].iloc[0]) == snap.session_date:
        book = _bk
cur_date = str(book["trading_date"].iloc[0]) if not book.empty else (str(daily["trading_date"].iloc[-1]) if not daily.empty else "")
prev = daily[daily["trading_date"].astype(str) < cur_date] if cur_date else daily.iloc[:-1]
ref = float(prev["close"].iloc[-1]) if not prev.empty else float("nan")
if snap is not None and np.isfinite(snap.ref_price):
    ref = snap.ref_price                  # giá đóng cửa phiên liền trước phiên đang phân tích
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


chg = px - ref if np.isfinite(ref) else float("nan")
chg_pct = chg / ref * 100 if np.isfinite(ref) and ref else float("nan")
sp_src = {"quote": f"sổ lệnh {m.n_quote_days} phiên", "est": "ước lượng từ nến"}.get(m.spread_source, "chưa có")

if snap is not None:
    _t = pd.Timestamp(snap.last_bar).tz_convert(TZ) + pd.Timedelta(minutes=1) if snap.last_bar else None
    _when = f"{_t:%H:%M} {_t:%d/%m}" if _t is not None else f"{pd.Timestamp(snap.session_date):%d/%m}"
    if snap.n_bars == 0 and snap.phase in ("pre", "open"):
        live_tag = (f'<span class="tagx" style="color:{UP};border-color:{UP}55">Phiên {pd.Timestamp(snap.session_date):%d/%m}'
                    f' · chờ khớp lệnh liên tục</span>')
    elif snap.source == "ssi" and snap.phase == "open":
        live_tag = f'<span class="tagx" style="color:{UP};border-color:{UP}55">Realtime {_when}</span>'
    elif snap.source == "ssi":
        live_tag = f'<span class="tagx" style="color:{ACCENT};border-color:{ACCENT}55">Ngoài giờ giao dịch · dữ liệu tới {_when}</span>'
    else:
        live_tag = f'<span class="tagx" style="color:{REF};border-color:{REF}66">Chưa kết nối SSI · dữ liệu đã lưu tới {_when}</span>'
elif live_on:
    live_tag = f'<span class="tagx" style="color:{DOWN};border-color:{DOWN}55">Không có dữ liệu realtime</span>'
else:
    live_tag = (f'<span class="tagx">Dữ liệu đã lưu tới {pd.Timestamp(str(_last_bar_day)):%d/%m}</span>'
                if _last_bar_day else "")
@st.fragment(run_every=LIVE_REFRESH_S if feed is not None else None)
def symbar_view():
    """Thanh thông tin mã; có WebSocket thì giá và nhãn thời gian tự cập nhật vài giây một lần."""
    p, tag = px, live_tag
    if feed is not None:
        t = feed.trade(symbol, datetime.now(TZ).date().isoformat())
        if feed.is_fresh(t):
            p = t["last_price"]
            tag = (f'<span class="tagx" style="color:{UP};border-color:{UP}55">'
                   f'Realtime {pd.Timestamp(t["ts"]).tz_convert(TZ):%H:%M:%S}</span>')
    c = p - ref if np.isfinite(ref) else float("nan")
    cp = c / ref * 100 if np.isfinite(ref) and ref else float("nan")
    st.markdown(f"""
<div class="symbar">
  <div class="sym"><span class="code">{symbol}</span><span class="tagx">{board}</span>
    <span class="tagx">{universe_src.get(symbol, '')}</span>{tag}</div>
  <div class="px"><span class="p" style="color:{px_color(p)}">{kd(p)}</span>
    <span class="c" style="color:{px_color(p)}">{'+' if c > 0 else ''}{kd(c)} ({'+' if cp > 0 else ''}{vn(cp, 2)}%)</span></div>
  <div class="kv">
    <div>Tham chiếu<b style="color:{REF}">{kd(ref)}</b></div>
    <div>Trần<b style="color:{CEIL}">{kd(ceil_px)}</b></div>
    <div>Sàn<b style="color:{FLOOR}">{kd(floor_px)}</b></div>
    <div>KL bình quân<b>{vn(m.adv)}</b></div>
    <div>GTGD bình quân<b>{vn(m.adv_value / 1e9, 1)} tỷ</b></div>
    {f'<div>KL hôm nay<b>{vn(snap.volume_ratio_raw, 2)}×</b></div>' if snap is not None and np.isfinite(snap.volume_ratio_raw) else ''}
    <div>Biến động ngày<b>{vn((snap.sigma_live if snap is not None else m.sigma_daily) * 100, 2)}%</b></div>
    <div>Spread<b>{vn(snap.spread_live_bps if snap is not None else m.spread_bps, 1)} bps</b></div>
  </div>
</div>""", unsafe_allow_html=True)


with symbar_slot.container():
    symbar_view()

# ================================================================ cột giữa: chi phí ước tính
with c_cost:
    with st.container(border=True, key="p_cost"):
        panel_head("Chi phí ước tính")
        # thứ hạng so cùng một cơ sở: chi phí của mọi mã tính trên dữ liệu đã lưu (không phải con số realtime ở trên)
        _cut = f" theo dữ liệu đã lưu tới {pd.Timestamp(str(_last_bar_day)):%d/%m}" if _last_bar_day else ""
        rank_txt = f"Rẻ thứ {pos[0] + 1}/{len(ranked)} mã trong rổ{_cut}" if len(pos) else ""
        if snap is not None:
            src_txt = "SSI" if snap.source == "ssi" else "phiên gần nhất đã lưu"
            head = (f'Chưa lấy được dữ liệu từ SSI ({live_fallback}), đang dùng phiên gần nhất đã lưu. '
                    if live_fallback else "")
            if snap.n_bars == 0:
                body = (f'Phiên {pd.Timestamp(snap.session_date):%d/%m} chưa có nến 1 phút nào (chưa tới giờ hoặc đang khớp '
                        'lệnh định kỳ mở cửa): giá tham chiếu là giá đóng cửa phiên trước; thanh khoản, biến động, spread '
                        'chưa điều chỉnh theo hôm nay. Tải lại trang sau 9:15 để có dữ liệu trong phiên.')
            else:
                body = (f'Phiên {pd.Timestamp(snap.session_date):%d/%m} ({src_txt}), {snap.n_bars} nến 1 phút tới thời điểm '
                        f'phân tích: khối lượng <b>{vn(snap.volume_ratio_raw, 2)}×</b> bình thường cùng giờ'
                        f' (dùng {vn(snap.volume_ratio, 2)}×), biến động <b>×{vn(snap.sigma_ratio, 2)}</b>, '
                        f'spread <b>×{vn(snap.spread_ratio, 2)}</b> so với {snap.spread_base_label}.')
            live_strip = f'<div class="live-strip{" warn" if live_fallback else ""}">{head}{body}</div>'
        elif live_on:
            live_strip = (f'<div class="live-strip warn">Không lấy được dữ liệu realtime ({live_err}). '
                          'Đang tính bằng dữ liệu đã lưu.</div>')
        else:
            live_strip = ""
        st.markdown(f"""
<div class="order-line"><b style="color:{UP if side_key == 'buy' else DOWN}">{side}</b> <b>{symbol}</b> {vn(order_bn, 1)} tỷ đồng,
  tức {vn(qty)} cổ phiếu ({vn(qty / LOT)} lô) ở giá {kd(px)}</div>{live_strip}
<div class="cost">
  <div><div class="num" style="color:{color}">{vn(est.total_bps, 1)}<small>bps</small></div>
    <div class="vnd">tương đương {money(est.total_value_cost(px))} chi phí ẩn</div></div>
  <div><span class="chip" style="background:{color}1A;color:{color}">{tier_label}</span>
    <div class="rank">{rank_txt}</div></div>
</div>""", unsafe_allow_html=True)

        hs_, im_ = (est.half_spread_bps or 0), (est.impact_bps or 0)
        sh = hs_ / (hs_ + im_) * 100 if (hs_ + im_) > 0 else 50
        st.markdown(f"""
<div class="split"><div style="width:{sh:.1f}%;background:{ACCENT}"></div><div style="width:{100 - sh:.1f}%;background:{REF}"></div></div>
<div class="split-legend"><span><i style="background:{ACCENT}"></i>Nửa spread <b>{vn(hs_, 1)} bps</b></span>
<span><i style="background:{REF}"></i>Tác động thị trường <b>{vn(im_, 1)} bps</b></span></div>
<div class="sub" style="margin-top:4px">Nếu tác động thực tế thấp hoặc cao hơn giả định (k từ {vn(K_LOW, 1)} tới {vn(K_HIGH, 1)}):
  <b>{vn(hs_ + im_ * K_LOW / k, 1)}–{vn(hs_ + im_ * K_HIGH / k, 1)} bps</b></div>
<div class="grid4">
  <div><b>{vn(est.participation_of_adv * 100, 2)}%</b>Lệnh / KL ngày</div>
  <div><b>{liquidity_tier(est.participation_of_adv).split(' (')[0].capitalize()}</b>Quy mô lệnh</div>
  <div><b>{rec_window}</b>Khung giờ gợi ý</div>
  <div><b>{vn(qty)}</b>Cổ phiếu cần khớp</div>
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

        bk = latest_book_cost(storage, symbol, side_key, qty, quote=book if not book.empty else None)
        warn = bk is not None and bk["result"].unfilled_qty > 0
        too_big = np.isfinite(est.participation_of_adv) and est.participation_of_adv > EXTRAP_ADV
        st.markdown(f'<div class="note{" warn" if warn or too_big or (plan and plan["left"] > 0) else ""}"><b>{rec_sentence}</b>'
                    + ('.' if plan else f' ({rec_window}).')
                    + (' Sổ lệnh đang hiển thị không đủ cho cả lệnh; nên chia lệnh theo lịch ở tab bên dưới.' if warn else '')
                    + (f' Lệnh bằng {vn(est.participation_of_adv * 100, 1)}% khối lượng ngày, vượt {EXTRAP_ADV:.0%}: công thức '
                       'tác động đang được dùng ngoài vùng lệnh thường gặp nên chi phí có thể sai nhiều, chỉ nên xem '
                       'như mức tham khảo và chia lệnh qua nhiều phiên.' if too_big else '')
                    + '</div>', unsafe_allow_html=True)
        # Không tự tải lại cả trang (gây giật, mất chỗ đang xem): giá và sổ lệnh tự cập nhật ở các ô riêng,
        # còn chi phí và lịch chia lệnh tính lại khi người dùng đổi thông số hoặc bấm nút này.
        if feed is not None:
            c_note, c_btn = st.columns([3, 1.1], vertical_alignment="center")
            c_note.markdown(f'<div class="sub">Chi phí và lịch chia lệnh tính lúc {datetime.now(TZ):%H:%M:%S} '
                            f'theo giá {kd(px)}. Giá và sổ lệnh vẫn tự cập nhật.</div>', unsafe_allow_html=True)
            c_btn.button("Tính lại", key="recalc", icon=":material/refresh:", width="stretch",
                         help="Tính lại chi phí và lịch chia lệnh với giá, sổ lệnh và nến 1 phút mới nhất.")

# ================================================================ cột phải: sổ lệnh 3 mức giá + khớp ngay
@st.fragment(run_every=LIVE_REFRESH_S if feed is not None else None)
def book_view(stored: pd.DataFrame):
    """Sổ lệnh 3 mức giá + khớp ngay; có WebSocket thì tự cập nhật vài giây một lần."""
    book, from_feed, fresh = stored, False, False
    if feed is not None:
        if hasattr(feed, "flush_cache"):
            feed.flush_cache()                       # lưu sổ lệnh mới nhất để ngoài giờ / lần mở sau vẫn có
        lq = feed.quote_frame(symbol)                # sổ lệnh realtime mới nhất (đang chạy hoặc ảnh chụp gần nhất)
        try:
            newer = stored.empty or pd.to_datetime(lq["ts"].iloc[0]) >= pd.to_datetime(stored["ts"].iloc[0])
        except (TypeError, ValueError, KeyError, IndexError):
            newer = True
        if not lq.empty and newer:
            book, from_feed, fresh = lq, True, feed.is_fresh(feed.quote(symbol))
    bk = latest_book_cost(storage, symbol, side_key, qty, quote=book if not book.empty else None)
    if feed is not None:      # trạng thái kết nối realtime (yêu cầu của đề: hiển thị trạng thái kết nối dữ liệu)
        _bad = getattr(feed, "n_bad", {})
        age = f" · tin gần nhất {time.time() - feed.last_msg_at:.0f} giây trước" if feed.last_msg_at else ""
        st.markdown(f'<div class="sub" style="margin:-4px 0 6px 0">Kết nối realtime: '
                    f'<b style="color:{UP if feed.state == "connected" else DOWN}">'
                    f'{"đang kết nối" if feed.state == "connected" else "lỗi" if feed.state == "failed" else feed.state}</b>'
                    f'{age}'
                    + (f' · bỏ qua {sum(_bad.values())} tin không đọc được: {getattr(feed, "last_bad", "")}'
                       if sum(_bad.values()) else '')
                    + (f' · {feed.error}' if feed.error else '') + '</div>', unsafe_allow_html=True)
    book_ts = pd.to_datetime(book["ts"].iloc[0]) if not book.empty else None
    bts = f"{book_ts:%H:%M:%S %d/%m}" if book_ts is not None else ""
    # Sổ lệnh cũ hơn 2 phút (ngoài giờ giao dịch, mất kết nối hoặc chỉ có bộ dữ liệu phát hành) → ảnh chụp
    book_stale = book_ts is not None and (datetime.now(TZ) - book_ts).total_seconds() > BOOK_FRESH_SECONDS
    if not bts:
        head = "chưa có dữ liệu"
    elif from_feed and (fresh or not book_stale):
        head = f"realtime lúc {bts}"
    elif from_feed:
        head = f"ảnh chụp realtime gần nhất lúc {bts}"
    else:
        head = f"ảnh chụp lịch sử lúc {bts}"
    panel_head("Sổ lệnh", head)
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
<div class="sub" style="margin-top:14px"><b style="color:{INK}">{f'Nếu {side.lower()} toàn bộ lệnh vào sổ lệnh lúc {bts}' if book_stale else f'Nếu {side.lower()} ngay toàn bộ lệnh'}</b></div>
<div class="kvl">
  <span>Khớp được</span><b>{vn(r.fill_ratio * 100)}%</b>
  <span>Giá bình quân</span><b>{kd(r.avg_price)}</b>
  <span>Lệch so với giá giữa</span><b style="color:{DOWN if r.cost_bps > 0 else INK}">{bps(r.cost_bps)}</b>
  <span>Còn thiếu</span><b>{vn(r.unfilled_qty)} cp</b>
</div>
<div class="sub">Giá theo nghìn đồng. HOSE công bố 3 mức giá mỗi bên, HNX nhiều hơn.{' Đây là sổ lệnh đã lưu, không phải giá hiện tại; thanh khoản lúc bạn đặt lệnh có thể khác.' if book_stale else ''}</div>""", unsafe_allow_html=True)


with c_book:
    with st.container(border=True, key="p_book"):
        book_view(book)

profile = profile_for(storage, symbol)
sched = pd.DataFrame()
# ================================================================ các tab chi tiết
with st.container(border=True, key="p_tabs"):
    t_sched, t_liq, t_rank, t_valid, t_method = st.tabs([
        "Lịch chia lệnh", "Thanh khoản trong ngày", f"So sánh {len(ranked) if not ranked.empty else len(symbols)} mã",
        "Kiểm chứng", "Phương pháp"])
    with t_sched:
      if plan is not None:
        sched = vwap_schedule(qty, profile, "09:00", "15:00") if not profile.empty else pd.DataFrame()  # cho tab Kiểm chứng
        hz = plan["h"]
        s_names = {0: ("Phiên kế tiếp" if snap.next_session else f"Phiên {pd.Timestamp(snap.session_date):%d/%m}")}
        s_names.update({i: f"Phiên +{i}" for i in range(1, plan["n"])})
        if snap.next_session:
            s_names.update({i: f"Phiên kế tiếp +{i}" for i in range(1, plan["n"])})
        hz = hz.assign(phien=hz["session"].map(s_names))
        where0 = "phiên kế tiếp" if snap.next_session else f"phiên {pd.Timestamp(snap.session_date):%d/%m}"
        span = (f" đến {'hết phiên' if plan['end'] == SESSION_END else plan['end']}" if plan["n"] == 1
                else f", trải trên {plan['n']} phiên")
        basis = ("Phiên hôm nay đã đóng cửa nên lịch bắt đầu từ phiên kế tiếp, dùng lượng giao dịch bình quân lịch sử."
                 if snap.next_session else
                 f"Lượng giao dịch dự kiến của phần còn lại phiên này đã điều chỉnh theo thanh khoản hôm nay (bằng "
                 f"{vn(snap.volume_ratio, 2)} lần bình thường); các phiên sau dùng mức bình quân lịch sử.")
        verb = "mua" if side_key == "buy" else "bán"
        pv = vn(participation * 100)

        def _when(i: int) -> str:            # "14:45" hoặc "10:30 phiên +1": thời điểm kết thúc của khung i
            t = (pd.Timestamp(f"2000-01-01 {hz.loc[i, 'bin']}") + pd.Timedelta(minutes=15)).strftime("%H:%M")
            return t if hz.loc[i, "session"] == 0 else f"{t} ({hz.loc[i, 'phien'].lower()})"

        def _summary(col: str) -> tuple[int, str, str]:
            idx = hz.index[hz[col] > 0]
            if len(idx) == 0:
                return 0, "—", "—"
            return len(idx), hz.loc[idx[0], "bin"], _when(idx[-1])

        n_v, s_v, e_v = _summary("vwap_qty")
        n_p, s_p, e_p = _summary("pov_qty")
        ev0 = hz["expected_volume"].replace(0, np.nan)
        rate_v = float(np.nanmedian(hz["vwap_qty"] / ev0)) * 100 if n_v else float("nan")
        st.markdown(
            f'<p class="chart-title">Nên {verb} {vn(qty)} cổ phiếu {symbol} như thế nào?</p>'
            f'<p class="chart-sub" style="font-size:13px;color:{INK}">Lệnh lớn không nên đặt một lần vì sẽ đẩy giá. Hệ thống chia '
            f'lệnh thành nhiều lệnh nhỏ, mỗi lệnh đặt trong một khung 15 phút, bắt đầu từ {hz.loc[hz.index[0], "bin"]} {where0}{span}. '
            f'Có hai cách chia, bạn chọn một:</p>', unsafe_allow_html=True)
        left_txt = (f' Hết cửa sổ vẫn còn khoảng <b>{vn(plan["left"])}</b> cổ phiếu chưa {verb} được.'
                    if plan["left"] > 0 else "")
        st.markdown(
            f'<div class="ways">'
            f'<div class="way"><h4><span style="color:{ACCENT}">■</span> Cách 1: Rải đều theo nhịp thị trường (VWAP)</h4>'
            f'Chia thành <b>{n_v} lệnh nhỏ</b>, từ {s_v} tới {e_v}. Khung nào thị trường giao dịch sôi động thì đặt nhiều hơn, '
            f'nên lệnh luôn chỉ chiếm khoảng <b>{vn(rate_v, 1)}%</b> lượng giao dịch của thị trường.'
            f'<div class="fit">Hợp khi: không gấp, muốn giá {verb} bình quân sát giá trung bình của phiên (VWAP).</div></div>'
            f'<div class="way alt"><h4><span style="color:{MUTED}">■</span> Cách 2: {verb.capitalize()} nhanh, có giới hạn (POV)</h4>'
            f'Mỗi 15 phút {verb} tối đa <b>{pv}%</b> lượng giao dịch của thị trường cho tới khi đủ lệnh: chỉ cần '
            f'<b>{n_p} lệnh</b>, xong lúc <b>{e_p}</b>.{left_txt}'
            f'<div class="fit">Hợp khi: cần xong sớm, sợ giá chạy trong lúc chờ. Đổi lại dễ đẩy giá hơn ở những khung đầu.</div></div>'
            f'</div>', unsafe_allow_html=True)
        a, b = st.columns([2.1, 1.15], gap="large")
        with a:
            xi = list(range(len(hz)))
            lbl = (hz["phien"] + ", khung " + hz["bin"]).tolist()
            ev = hz["expected_volume"].replace(0, np.nan)
            cd = np.column_stack([lbl, hz["expected_volume"]])
            n1, n2 = "Cách 1: rải đều (VWAP)", f"Cách 2: {verb} nhanh (POV, tối đa {pv}%)"
            st.markdown(f'<p class="chart-title">Số cổ phiếu cần {verb} trong mỗi khung 15 phút</p>'
                        f'<p class="chart-sub">Mỗi cột là một lệnh nhỏ, đặt trong 15 phút bắt đầu từ giờ ghi ở trục dưới. '
                        f'Rê chuột vào cột để xem chi tiết.</p>', unsafe_allow_html=True)
            # trên: số cổ phiếu cần đặt mỗi khung (trục tự co theo cỡ lệnh); dưới: lệnh chiếm bao nhiêu % thị trường
            fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.66, 0.34], vertical_spacing=0.11)
            fig.add_bar(x=xi, y=hz["vwap_qty"], name=n1, marker_color=ACCENT, customdata=cd,
                        marker_line_width=0, row=1, col=1,
                        hovertemplate=f"%{{customdata[0]}}<br>Cách 1: {verb} %{{y:,.0f}} cổ phiếu"
                                      "<br>Thị trường dự kiến khớp %{customdata[1]:,.0f}<extra></extra>")
            fig.add_bar(x=xi, y=hz["pov_qty"], name=n2, customdata=cd,
                        marker_color=DOT, marker_line_width=0, row=1, col=1,
                        hovertemplate=f"%{{customdata[0]}}<br>Cách 2: {verb} %{{y:,.0f}} cổ phiếu"
                                      "<br>Thị trường dự kiến khớp %{customdata[1]:,.0f}<extra></extra>")
            r_vwap, r_pov = hz["vwap_qty"] / ev * 100, hz["pov_qty"] / ev * 100
            fig.add_scatter(x=xi, y=r_vwap, name=n1, showlegend=False, customdata=lbl, mode="lines+markers",
                            marker=dict(size=5), line=dict(color=ACCENT, width=2), row=2, col=1,
                            hovertemplate="%{customdata}<br>Cách 1 chiếm %{y:.1f}% lượng giao dịch<extra></extra>")
            fig.add_scatter(x=xi, y=r_pov, name=n2, showlegend=False, customdata=lbl, mode="lines+markers",
                            marker=dict(size=5), line=dict(color=MUTED, width=1.5), row=2, col=1,
                            hovertemplate="%{customdata}<br>Cách 2 chiếm %{y:.1f}% lượng giao dịch<extra></extra>")
            fig.add_hline(y=participation * 100, row=2, col=1, line=dict(color=AMBER, width=1.5, dash="dot"),
                          annotation_text=f"giới hạn {pv}%", annotation_position="top right",
                          annotation_font=dict(size=11, color=AMBER))
            plot_layout(fig, height=470, bargap=0.3, barmode="group")
            fig.add_annotation(x=0, xref="paper", y=0.335, yref="paper", xanchor="left", yanchor="bottom", showarrow=False,
                               text="Lệnh của bạn chiếm bao nhiêu % lượng cổ phiếu thị trường giao dịch trong khung "
                                    f"(vạch vàng: giới hạn {pv}%)", font=dict(size=12, color=INK))
            first = hz.groupby("session").head(1).index.tolist()
            for i in first[1:]:
                fig.add_vline(x=i - 0.5, line=dict(color=LINE, width=1.5, dash="dash"), row="all", col=1)
            for i in first:
                if (hz["session"] == hz.loc[i, "session"]).sum() < 4:      # phiên quá ngắn: nhãn sẽ đè lên nhau
                    continue
                fig.add_annotation(x=i - 0.4, y=1.0, yref="paper", text=hz.loc[i, "phien"], showarrow=False,
                                   xanchor="left", yanchor="top", font=dict(size=11, color=MUTED))
            # nhãn trục x: 1–2 phiên ghi từng giờ, nhiều phiên chỉ ghi đầu phiên sáng/chiều; bỏ nhãn quá sát nhau
            hours = ("09", "10", "11", "13", "14") if plan["n"] <= 2 else ("09", "13")
            cand = [i for i in xi if i in first or hz.loc[i, "bin"].endswith(":00") and hz.loc[i, "bin"][:2] in hours]
            if len(xi) <= 12:                                       # cửa sổ ngắn: ghi nhãn mọi khung
                cand = list(xi)
            gap = max(1, int(np.ceil(len(xi) * 48 / 1100)))       # ~48px cho một nhãn "HH:MM"
            tv = []
            for i in cand:
                if not tv or i - tv[-1] >= gap:
                    tv.append(i)
                elif i in first and tv[-1] not in first:           # ưu tiên nhãn đầu phiên
                    tv[-1] = i
            fig.update_xaxes(tickvals=tv, ticktext=[hz.loc[i, "bin"] for i in tv], tickangle=0, showgrid=False,
                             range=[-0.6, len(xi) - 0.4])
            fig.update_xaxes(showticklabels=False, row=1, col=1)
            top = float(np.nanmax([r_vwap.max(), r_pov.max(), participation * 100])) * 1.25
            fig.update_yaxes(title=dict(text="cổ phiếu", font=dict(color=MUTED, size=12)),
                             rangemode="tozero", tickformat="~s", row=1, col=1)
            fig.update_yaxes(title=dict(text="% thị trường", font=dict(color=MUTED, size=12)), range=[0, top],
                             ticksuffix="%", nticks=4, row=2, col=1)
            fig.update_layout(legend=dict(y=1.04, yanchor="bottom"), margin=dict(l=4, r=8, t=26, b=8))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.markdown(f'<p class="chart-sub" style="margin-top:2px">{basis} Đây là lịch gợi ý để bạn tự đặt lệnh; '
                        'hệ thống không gửi lệnh tới sàn.</p>', unsafe_allow_html=True)
        with b:
            over = plan["req"] > participation
            window = (f"từ giờ tới hết {'phiên kế tiếp' if snap.next_session else 'phiên'}" if plan["n"] == 1
                      else f"trong {plan['n']} phiên")
            st.markdown(f'<div class="big-stat"><div class="v" style="color:{AMBER if over else INK}">{vn(plan["req"] * 100, 1)}%</div>'
                        f'<div class="l">lệnh của bạn so với tổng lượng cổ phiếu {symbol} dự kiến được giao dịch {window}</div></div>',
                        unsafe_allow_html=True)
            if plan["left"] > 0:
                st.markdown(f'<div class="note warn">Lệnh quá lớn so với thanh khoản: với giới hạn {pv}% mỗi khung, hết cửa sổ '
                            f'còn khoảng <b>{vn(plan["left"])}</b> cổ phiếu chưa thực hiện. Nên kéo dài thêm phiên, '
                            'nâng giới hạn hoặc cân nhắc giao dịch thỏa thuận.</div>', unsafe_allow_html=True)
            elif not custom_win and plan["n"] > 1:
                st.markdown(f'<div class="note">Phần còn lại của {"phiên kế tiếp" if snap.next_session else "phiên này"} '
                            f'không đủ để {verb} hết mà vẫn giữ giới hạn {pv}% mỗi khung, nên lịch được kéo sang '
                            f'{plan["n"]} phiên.</div>', unsafe_allow_html=True)
            else:
                st.markdown(f'<div class="note">Lệnh đủ nhỏ để hoàn tất trong cửa sổ mà mỗi khung không vượt {pv}% '
                            'lượng giao dịch của thị trường.</div>', unsafe_allow_html=True)
            st.markdown(f'<p class="chart-sub" style="margin-top:10px">Bảng chi tiết: số cổ phiếu cần {verb} ở từng khung</p>',
                        unsafe_allow_html=True)
            cols = (["phien"] if plan["n"] > 1 else []) + ["bin", "vwap_qty", "pov_qty", "expected_volume"]
            show = hz[cols].assign(expected_volume=hz["expected_volume"].round(-2))
            st.dataframe(show, hide_index=True, width="stretch", height=300, column_config={
                "phien": st.column_config.TextColumn("Phiên"),
                "bin": st.column_config.TextColumn("Giờ", width="small"),
                "expected_volume": st.column_config.NumberColumn("Thị trường", format="localized",
                                                                 help="Lượng cổ phiếu cả thị trường dự kiến khớp trong khung"),
                "vwap_qty": st.column_config.NumberColumn("Cách 1 (VWAP)", format="localized"),
                "pov_qty": st.column_config.NumberColumn("Cách 2 (POV)", format="localized")})
      else:
        st.markdown(f'<p class="chart-sub">Rải {vn(qty)} cổ phiếu {symbol} theo nhịp khối lượng quen thuộc của mã này, '
                    f'trong khung {start_bin}–{end_bin}.</p>', unsafe_allow_html=True)
        if profile.empty:
            st.info("Cần ít nhất 3 phiên nến 1 phút để dựng hồ sơ khối lượng. Chạy `python scripts/fetch_history.py`.")
        else:
            sched = vwap_schedule(qty, profile, start_bin, end_bin)
            vwap_over = participation_breaches(sched, profile, participation)
            req = required_participation(qty, profile, start_bin, end_bin)
            pov = pov_schedule(qty, profile, participation, start_bin, end_bin)
            a, b = st.columns([2.3, 1], gap="large")
            with a:
                fig = go.Figure()
                fig.add_bar(x=sched["bin"], y=sched["qty"], name="Lệnh con theo lịch VWAP", marker_color=ACCENT,
                            marker_line_width=0, hovertemplate="%{x}: %{y:,.0f} cổ phiếu<extra></extra>")
                _pf = profile[profile["mean_volume"] > 0]
                fig.add_scatter(x=_pf["bin"], y=_pf["mean_volume"], name="Khối lượng thị trường bình quân (trục phải)",
                                yaxis="y2", mode="lines", line=dict(color=MUTED, width=1.5, dash="dot"))
                plot_layout(fig, height=360, bargap=0.35)
                fig.update_layout(yaxis=dict(title=dict(text="cổ phiếu / khung", font=dict(color=MUTED, size=12)),
                                             rangemode="tozero", tickformat="~s"),
                                  yaxis2=dict(overlaying="y", side="right", showgrid=False, rangemode="tozero",
                                              tickformat="~s", tickfont=dict(color=MUTED),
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
                if not vwap_over.empty:
                    st.markdown(f'<div class="note warn">Lịch VWAP (không có trần tham gia) vượt {vn(participation * 100)}% '
                                f'khối lượng kỳ vọng ở {len(vwap_over)}/{len(sched)} khung, cao nhất '
                                f'{vn(float(vwap_over["rate"].max()) * 100, 1)}% ({vwap_over.loc[vwap_over["rate"].idxmax(), "bin"]}). '
                                'Lịch POV tuân thủ giới hạn nhưng có thể không hoàn tất.</div>', unsafe_allow_html=True)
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
                    f'xếp từ rẻ đến đắt. Đang dùng {k_note}. Bảng tính trên dữ liệu đã lưu tới {pd.Timestamp(str(_last_bar_day)):%d/%m} cho mọi mã (cùng một cơ sở), nên có thể khác chi phí realtime của mã đang xem.</p>', unsafe_allow_html=True)
        if ranked.empty:
            st.info("Chưa có mã nào đủ dữ liệu để so sánh.")
        else:
            view = ranked[["symbol", "last_price", "adv_value_bn", "q_over_adv_pct", "spread_bps",
                           "half_spread_bps", "impact_bps", "total_cost_bps"]].copy()
            view.insert(1, "board", view["symbol"].map(boards))
            st.dataframe(view, hide_index=True, width="stretch", height=480, column_config={
                "symbol": st.column_config.TextColumn("Mã"),
                "board": st.column_config.TextColumn("Sàn"),
                "last_price": st.column_config.NumberColumn("Giá", format="localized"),
                "adv_value_bn": st.column_config.NumberColumn("GTGD bình quân (tỷ)", format="%.1f"),
                "q_over_adv_pct": st.column_config.NumberColumn("Lệnh / KL ngày", format="%.2f%%"),
                "spread_bps": st.column_config.NumberColumn("Spread (bps)", format="%.1f"),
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
                                f'<div class="l">sai số trung bình của spread ước lượng <b>thô</b> (chưa hiệu chỉnh, trong mẫu) '
                                f'trên {vn(len(pairs))} cặp mã × phiên, tương quan thứ hạng {vn(main.iloc[-1], 2)}</div></div>'
                                '<div style="height:10px"></div>',
                                unsafe_allow_html=True)
                    compact = acc.iloc[:, [0, 2, -1]].copy()
                    compact.columns = ["Cách ước lượng", "Sai số (bps)", "Spearman"]
                    compact["Cách ước lượng"] = compact["Cách ước lượng"].str.replace("Ước lượng thô = ", "Thô: ")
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
                oos = spread_oos(str(DB_PATH), str(settings.universe_path))
                if not oos.empty:
                    st.markdown('<p class="chart-title">Spread sau hiệu chỉnh, kiểm định ngoài mẫu</p>'
                                '<p class="chart-sub">mỗi phiên chỉ dùng các phiên trước nó để ước lượng phần bù, rồi đo sai số '
                                'trên phiên đó; app dùng spread ước lượng cho mã chưa đủ sổ lệnh thật</p>', unsafe_allow_html=True)
                    tbl = oos.pivot_table(index="cách", columns="nhóm", values="MAE bps", sort=False)
                    tbl = tbl[[c for c in ("tất cả", "cao", "vừa", "thấp") if c in tbl.columns]]
                    bias = oos[oos["nhóm"] == "tất cả"].set_index("cách")["lệch TB bps"]
                    tbl.insert(1, "lệch TB (tất cả)", bias)
                    n_test = int(oos.loc[oos["nhóm"] == "tất cả", "n"].iloc[0])
                    st.dataframe(tbl.round(2), width="stretch", column_config={
                        "cách": st.column_config.TextColumn("Cách"),
                        "tất cả": st.column_config.NumberColumn(f"MAE tất cả ({vn(n_test)} cặp)", format="%.2f"),
                        "cao": st.column_config.NumberColumn("MAE thanh khoản cao", format="%.2f"),
                        "vừa": st.column_config.NumberColumn("MAE vừa", format="%.2f"),
                        "thấp": st.column_config.NumberColumn("MAE thấp", format="%.2f"),
                        "lệch TB (tất cả)": st.column_config.NumberColumn("Lệch TB", format="%.2f")})
                    st.caption("Hệ số nhân median(thật/ước lượng) từng được dùng nhưng làm sai số ngoài mẫu tăng, nhất là ở "
                               "nhóm thanh khoản thấp, nên app chuyển sang phần bù cộng median(thật − ước lượng).")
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
                           "của từng khung cộng nửa spread, không vượt giới hạn tham gia, không có phản ứng giá do chính lệnh. "
                           "Chênh lệch giữa hai cách là độ bám VWAP trong giả định, không phải số tiền tiết kiệm thật.")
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
                        st.markdown(f'<p class="chart-title">Rải theo lịch bám VWAP ngày sát hơn dồn lệnh ở {better}/{len(sv)} mã</p>'
                                    '<p class="chart-sub">độ lệch tuyệt đối giá khớp so với VWAP ngày (tracking error), lệnh bằng '
                                    '2% khối lượng ngày (bps); không phải chi phí tiết kiệm được</p>',
                                    unsafe_allow_html=True)
                        f1, f2 = st.columns(2)
                        f1.metric("Tỷ lệ khớp trung bình, rải theo lịch", f"{vn(sv['scheduled_fill_mean'].mean() * 100, 1)}%")
                        f2.metric("Tỷ lệ khớp trung bình, dồn lệnh", f"{vn(sv['lumped_fill_mean'].mean() * 100, 1)}%")
                        fig = go.Figure()
                        fig.add_bar(x=sv["symbol"], y=sv["lumped_abs_mean_bps"], name="Dồn lệnh đầu phiên",
                                    marker_color=DOT, marker_line_width=0)
                        fig.add_bar(x=sv["symbol"], y=sv["scheduled_abs_mean_bps"], name="Rải theo lịch VWAP",
                                    marker_color=ACCENT, marker_line_width=0)
                        plot_layout(fig, height=360, barmode="overlay", bargap=0.25)
                        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
                        thin = sv.loc[sv["scheduled_fill_mean"] < 0.95, "symbol"].tolist()
                        st.caption("Lịch VWAP được dựng để bám hồ sơ khối lượng nên bám VWAP ngày sát hơn là kỳ vọng theo "
                                   "thiết kế. Mô phỏng giả định khớp tại VWAP từng khung, tối đa 25% khối lượng khung, không có "
                                   "phản ứng giá do chính lệnh."
                                   + (f" {len(thin)} mã khớp dưới 95% theo lịch (thanh khoản mỏng): {', '.join(thin)}." if thin else ""))

    with t_method:
        to = participation_tradeoff(est.participation_of_adv, est.sigma_daily, k,
                                    RISK_AVERSION.get(p_mode, 1.0)) if np.isfinite(est.sigma_daily) else pd.DataFrame()
        if not to.empty and np.isfinite(est.participation_of_adv):
            lam = RISK_AVERSION.get(p_mode, 1.0)
            st.markdown(f'<p class="chart-title">Chọn % tham gia cho lệnh hiện tại</p><p class="chart-sub">'
                        f'Lệnh {vn(qty)} cổ phiếu {symbol} = {vn(est.participation_of_adv * 100, 2)}% khối lượng ngày, '
                        f'σ ngày {vn(est.sigma_daily * 100, 2)}%, k = {vn(k, 2)}, λ = {vn(lam, 0)}. Điểm thấp nhất của '
                        'đường tổng là mức tham gia tối ưu.</p>', unsafe_allow_html=True)
            x = to["rho"] * 100
            hov = np.column_stack([to["sessions"]])
            fig = go.Figure()
            fig.add_scatter(x=x, y=to["impact_bps"], name="Tác động giá", mode="lines", line=dict(color=ACCENT, width=2),
                            hovertemplate="ρ %{x:.0f}%: %{y:.1f} bps<extra></extra>")
            fig.add_scatter(x=x, y=to["risk_bps"] * lam, name=f"Rủi ro giá chạy × λ", mode="lines",
                            line=dict(color=MUTED, width=2), customdata=hov,
                            hovertemplate="ρ %{x:.0f}%: %{y:.1f} bps, mất %{customdata[0]:.2f} phiên<extra></extra>")
            fig.add_scatter(x=x, y=to["objective_bps"], name="Tổng", mode="lines", line=dict(color=INK, width=2.5),
                            hovertemplate="ρ %{x:.0f}%: %{y:.1f} bps<extra></extra>")
            if np.isfinite(rho_star):
                fig.add_vline(x=rho_star * 100, line=dict(color=AMBER, width=1.5, dash="dot"),
                              annotation_text=f"ρ* = {vn(rho_star * 100)}%", annotation_position="top",
                              annotation_font=dict(size=11, color=AMBER))
            plot_layout(fig, height=300)
            fig.update_xaxes(title=dict(text="% khối lượng thị trường mỗi khung (ρ)", font=dict(color=MUTED, size=12)),
                             ticksuffix="%", showgrid=False)
            fig.update_yaxes(title=dict(text="bps", font=dict(color=MUTED, size=12)), rangemode="tozero")
            fig.update_layout(legend=dict(y=1.04, yanchor="bottom"), margin=dict(l=4, r=8, t=26, b=8))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        st.markdown(f"""
<div class="method">

**Chi phí kỳ vọng = nửa spread + tác động thị trường**, tính bằng bps (1 bps = 0,01% giá trị lệnh).

- **Spread** = (giá chào bán tốt nhất − giá chào mua tốt nhất) / giá giữa × 10.000, trung bình theo thời gian trong khớp lệnh
  liên tục. Mã chưa đủ sổ lệnh dùng ước lượng từ nến 1 phút: max(1 bước giá, Abdi & Ranaldo 2017), cộng phần bù
  median(thật − ước lượng) theo nhóm thanh khoản, không thấp hơn 1 bước giá (kiểm định ngoài mẫu ở tab Kiểm chứng).
- **Tác động thị trường** (Almgren và cộng sự, 2005) = k × biến động ngày × √(khối lượng lệnh / khối lượng bình quân ngày)
  × 10.000, với k = 0,6 theo tài liệu (Bouchaud và cộng sự, 2018; Tóth và cộng sự, 2011). k hiệu chuẩn từ dữ liệu
  (tab Kiểm chứng) chỉ là **proxy**: hồi quy |lợi suất khung 15 phút| theo khối lượng toàn thị trường, nên đo quan hệ
  biến động–khối lượng chứ không đo tác động của một lệnh cụ thể, và ngoài mẫu không dự báo tốt hơn k = 0,6. Vì vậy
  giao diện luôn dùng k = 0,6; kết quả dùng để so sánh tương đối, không phải chi phí bảo đảm.
- **Lịch VWAP** chia lệnh theo tỷ trọng khối lượng median của từng khung 15 phút. **Giới hạn tham gia** ρ chặn mỗi lệnh con
  không vượt ρ × khối lượng thị trường của khung (lịch POV).
- **ρ tối ưu** (Almgren & Chriss, 2000): mua với tỷ lệ ρ thì mất q/ρ phiên (q = lệnh / KL ngày). Tác động = k·σ·√ρ, rủi ro
  giá trôi = σ·√(q/(3ρ)). Cực tiểu tác động + λ × rủi ro cho ρ* = λ·√(q/3)/k, chặn trong 5–50%. *Cân bằng* λ = 1,
  *Cần xong nhanh* λ = 2. λ là khẩu vị rủi ro của người đặt lệnh, k là giả định nên ρ* là tối ưu theo mô hình.
- **Quy mô lệnh** (Kissell, 2013): dưới 1% khối lượng ngày là nhỏ, 1–5% vừa, 5–20% lớn, trên 20% rất lớn.
- **Kết hợp dữ liệu realtime**: nến 1 phút của phiên đang diễn ra (REST SSI, không cần OTP) tới thời điểm phân tích,
  so với các phiên đã thu TRƯỚC phiên đó. Ba tỷ số hôm nay/bình thường: khối lượng đã khớp so với mức thường thấy tới
  cùng giờ (thay ADV bằng ADV × tỷ số), độ lệch chuẩn lợi suất 1 phút (nhân vào σ ngày), spread ước lượng từ nến (nhân
  vào spread nền). Đầu phiên dữ liệu còn ít nên tỷ số được co về 1 (tỷ số^w, w tăng dần tới 1). Lịch chia lệnh bắt đầu từ
  khung 15 phút hiện tại; phiên đang diễn ra dùng khối lượng kỳ vọng đã điều chỉnh, các phiên sau dùng bình quân lịch sử.
  Không chọn khung thời gian thì hệ thống tính tới hết phiên và tự kéo sang phiên sau (tối đa 5) khi không đủ với giới hạn
  tham gia. Giá khớp và sổ lệnh 3 mức giá cập nhật qua luồng WebSocket SSI (không cần OTP); mất kết nối thì dùng bản đã lưu.
- **Màu** theo quy ước bảng giá: một phần ba rẻ nhất rổ màu xanh, giữa màu vàng, một phần ba đắt nhất màu đỏ.

**Giới hạn:** HOSE chỉ công bố 3 mức giá nên chỉ đo được thanh khoản nhìn thấy; lệnh ẩn, thỏa thuận và lô lẻ nằm ngoài mô hình.
Spread ước lượng từ nến có sai số lớn hơn ở mã ít giao dịch. Mô phỏng dùng dữ liệu quá khứ, không gồm phản ứng của thị trường
với chính lệnh của bạn, nên chỉ đo độ bám VWAP, không đo số tiền tiết kiệm.

</div>""", unsafe_allow_html=True)

st.markdown(f'<div class="foot"><span>Dữ liệu SSI FastConnect API. Công cụ phân tích phục vụ học tập, không phải khuyến nghị '
            f'đầu tư và không đặt lệnh thật.</span><span>Cập nhật {now:%H:%M, %d/%m/%Y}</span></div>',
            unsafe_allow_html=True)
