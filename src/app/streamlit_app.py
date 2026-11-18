"""TCA-VN — giao diện ước lượng chi phí thực thi & lịch chia lệnh.

Chạy từ thư mục gốc dự án:  streamlit run src/app/streamlit_app.py
(Giao diện sáng + font Montserrat cấu hình trong .streamlit/config.toml)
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
                                   paired_observations, update_spread_daily)
from data.storage import Storage  # noqa: E402
from finance.impact import DEFAULT_K, estimate_cost, liquidity_tier  # noqa: E402
from finance.schedule import pov_schedule, recommend_horizon, required_participation, vwap_schedule  # noqa: E402
from finance.simulate import simulate_execution  # noqa: E402
from finance.volume_profile import session_bins  # noqa: E402
from ssi_api.config import SPREAD_CAL_PATH, VN_TZ, get_settings  # noqa: E402

st.set_page_config(page_title="TCA-VN | Chi phí thực thi lệnh lớn", page_icon="📊", layout="wide",
                   initial_sidebar_state="collapsed")

# ================================================================ bảng màu & kiểu chữ
INK, MUTED, LINE, BRAND = "#0F1E33", "#5B6B80", "#E3E8EF", "#0A3D7A"
GREEN, AMBER, RED, PAPER = "#0E9F6E", "#E8A317", "#D92D3A", "#F3F5F8"
FONT = "Montserrat, sans-serif"

st.markdown(f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Montserrat:wght@400;500;600;700&display=swap');
.block-container {{ padding-top: 1.2rem; padding-bottom: 2rem; max-width: 1360px; }}
[data-testid="stSidebar"], [data-testid="collapsedControl"] {{ display: none; }}

.topbar {{ display:flex; align-items:center; justify-content:space-between; gap:16px;
          background:#fff; border:1px solid {LINE}; border-radius:8px; padding:14px 20px; margin-bottom:14px; }}
.brand {{ display:flex; align-items:baseline; gap:14px; flex-wrap:wrap; }}
.brand .mark {{ font-weight:700; font-size:22px; color:{BRAND}; letter-spacing:-0.3px; }}
.brand .sub {{ font-size:13.5px; color:{MUTED}; }}
.status {{ display:flex; align-items:center; gap:8px; font-size:12.5px; color:{MUTED}; white-space:nowrap; }}
.dot {{ width:8px; height:8px; border-radius:50%; display:inline-block; }}

.panel-title {{ font-weight:600; font-size:15px; color:{INK}; margin:0 0 2px 0; }}
.panel-hint {{ font-size:12.5px; color:{MUTED}; margin-bottom:10px; }}

.quote-head {{ display:flex; align-items:flex-end; justify-content:space-between; gap:12px; flex-wrap:wrap; }}
.quote-sym {{ font-size:13px; color:{MUTED}; }}
.quote-sym b {{ color:{INK}; font-size:15px; }}
.quote-big {{ font-size:44px; font-weight:700; line-height:1.05; letter-spacing:-1px; font-variant-numeric:tabular-nums; }}
.quote-big small {{ font-size:18px; font-weight:600; margin-left:4px; }}
.quote-vnd {{ font-size:14px; color:{INK}; font-weight:500; margin-top:2px; font-variant-numeric:tabular-nums; }}
.badge {{ display:inline-block; font-size:12px; font-weight:600; padding:3px 10px; border-radius:999px; }}

.kpis {{ display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:10px; margin-top:4px; }}
.kpi {{ border:1px solid {LINE}; border-radius:6px; padding:10px 12px; background:#fff; }}
.kpi .l {{ font-size:12px; color:{MUTED}; }}
.kpi .v {{ font-size:18px; font-weight:600; color:{INK}; font-variant-numeric:tabular-nums; margin-top:2px; }}
.kpi .n {{ font-size:11.5px; color:{MUTED}; margin-top:2px; }}

.advice {{ border-left:3px solid {BRAND}; background:#EEF3FA; padding:10px 14px; border-radius:4px;
          font-size:13.5px; color:{INK}; margin-top:6px; line-height:1.55; }}
.warn {{ border-left:3px solid {AMBER}; background:#FDF6E7; padding:10px 14px; border-radius:4px;
        font-size:13.5px; color:{INK}; margin-top:10px; line-height:1.55; }}
.chart-title {{ font-weight:600; font-size:14px; color:{INK}; margin:4px 0 0 2px; }}
.split {{ display:flex; height:14px; border-radius:4px; overflow:hidden; margin:14px 0 6px 0; background:{LINE}; }}
.split div {{ height:100%; }}
.split-legend {{ display:flex; gap:18px; font-size:12.5px; color:{MUTED}; flex-wrap:wrap; }}
.split-legend span i {{ display:inline-block; width:10px; height:10px; border-radius:2px; margin-right:6px; vertical-align:-1px; }}
.footer {{ font-size:12px; color:{MUTED}; margin-top:24px; padding-top:12px; border-top:1px solid {LINE}; }}

div[data-testid="stTabs"] button p {{ font-size:14px; font-weight:600; }}
@media (max-width: 900px) {{ .kpis {{ grid-template-columns:repeat(2, minmax(0,1fr)); }} .quote-big {{ font-size:36px; }} }}
</style>
""", unsafe_allow_html=True)


def plot_layout(fig: go.Figure, height: int = 320, **kw) -> go.Figure:
    fig.update_layout(height=height, font=dict(family=FONT, size=12, color=INK), paper_bgcolor="#fff",
                      plot_bgcolor="#fff", margin=dict(l=10, r=10, t=40, b=10), hoverlabel=dict(font_family=FONT),
                      legend=dict(orientation="h", y=1.08, x=0, font=dict(size=11.5)), **kw)
    fig.update_xaxes(gridcolor=LINE, linecolor=LINE, zeroline=False)
    fig.update_yaxes(gridcolor=LINE, linecolor=LINE, zeroline=False)
    return fig


# ================================================================ định dạng số kiểu Việt Nam
def vn(x, d: int = 0) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    s = f"{x:,.{d}f}"
    return s.replace(",", "§").replace(".", ",").replace("§", ".")


def bps(x, d: int = 1) -> str:
    return "—" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{vn(x, d)} bps"


def tier_color(rank_share: float) -> tuple[str, str]:
    """Màu theo vị trí trong rổ: 1/3 rẻ nhất xanh, giữa vàng, 1/3 đắt nhất đỏ (quy ước bảng giá)."""
    if np.isnan(rank_share):
        return MUTED, "Chưa xếp hạng"
    if rank_share <= 1 / 3:
        return GREEN, "Rẻ so với rổ"
    if rank_share <= 2 / 3:
        return AMBER, "Trung bình so với rổ"
    return RED, "Đắt so với rổ"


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


@st.cache_data(ttl=300, show_spinner="Đang cập nhật spread theo ngày…")
def refresh_spreads(db_path: str, universe_path: str) -> int:
    stg = Storage(db_path)
    return update_spread_daily(stg, stg.symbols(), load_boards(Path(universe_path)))


@st.cache_data(ttl=300, show_spinner="Đang tính chi phí cho cả rổ…")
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
if not symbols:
    st.error("Cơ sở dữ liệu chưa có mã nào. Chạy `python scripts/fetch_history.py`.")
    st.stop()

# ================================================================ thanh trên cùng
now = datetime.now(ZoneInfo(VN_TZ))
lg = status["log"]
hb = lg[lg["event"].isin(["heartbeat", "start", "connection"])] if not lg.empty else lg
if not hb.empty and (now - pd.to_datetime(hb["ts"].iloc[0])).total_seconds() < 180:
    dot, state = GREEN, "Đang nhận dữ liệu realtime"
elif not hb.empty:
    dot, state = MUTED, f"Bộ thu dừng lúc {pd.to_datetime(hb['ts'].iloc[0]):%H:%M %d/%m}"
else:
    dot, state = MUTED, "Chưa chạy bộ thu realtime"
last_q = (status["quotes"]["last_ts"] or "")[11:19]
st.markdown(f"""
<div class="topbar">
  <div class="brand"><span class="mark">TCA-VN</span>
    <span class="sub">Ước lượng chi phí và lịch chia lệnh cho lệnh lớn trên cổ phiếu Việt Nam</span></div>
  <div class="status"><span class="dot" style="background:{dot}"></span>{state}
    {f'&nbsp;&nbsp;Sổ lệnh mới nhất {last_q}' if last_q else ''}</div>
</div>""", unsafe_allow_html=True)

# ================================================================ phiếu lệnh | báo giá
c_ticket, c_quote = st.columns([1, 2.1], gap="medium")

with c_ticket:
    with st.container(border=True):
        st.markdown('<p class="panel-title">Lệnh giả định</p>'
                    '<p class="panel-hint">Không đặt lệnh thật. Chỉ ước lượng chi phí trước khi giao dịch.</p>',
                    unsafe_allow_html=True)
        default_sym = symbols.index("TCB") if "TCB" in symbols else 0
        symbol = st.selectbox("Mã cổ phiếu", symbols, index=default_sym,
                              format_func=lambda s: f"{s}   {boards.get(s, '')}")
        side = st.segmented_control("Chiều lệnh", ["Mua", "Bán"], default="Mua", width="stretch") or "Mua"
        side_key = "buy" if side == "Mua" else "sell"
        order_bn = st.number_input("Giá trị lệnh (tỷ đồng)", min_value=0.1, max_value=500.0, value=2.0, step=0.5,
                                   format="%.1f")
        order_value = order_bn * 1e9
        bins = session_bins() + ["15:00"]
        start_bin, end_bin = st.select_slider("Khung thời gian thực thi", options=bins, value=("09:00", "15:00"))
        participation = st.slider("Tối đa % khối lượng thị trường mỗi 15 phút", 5, 50, 20, 5,
                                  help="Giới hạn tham gia (POV): lệnh con không vượt tỷ lệ này so với khối lượng khớp "
                                       "của thị trường trong cùng khung") / 100
        use_cal = st.toggle("Dùng hệ số k hiệu chuẩn từ dữ liệu", value=False,
                            help="Mặc định k = 0,6 theo tài liệu. Bật để dùng k ước lượng từ nến 1 phút của rổ mã.")

k, k_note = DEFAULT_K, "k = 0,6 theo tài liệu"
if use_cal:
    try:
        k_cal, n_obs, r2 = calibrated_k(str(DB_PATH))
        if np.isfinite(k_cal) and k_cal > 0:
            k = float(np.clip(k_cal, 0.1, 3.0))
            k_note = f"k = {vn(k, 2)} hiệu chuẩn trên {vn(n_obs)} quan sát (R² {vn(r2, 2)})"
    except Exception as exc:  # noqa: BLE001
        k_note = f"Không hiệu chuẩn được ({exc}), dùng k = 0,6"

try:
    m = compute_symbol_metrics(storage, symbol, spread_cal)
except Exception as exc:  # noqa: BLE001
    st.error(f"Không tính được chỉ số cho {symbol}: {exc}")
    st.stop()
if not m.last_price or np.isnan(m.adv) or m.adv <= 0:
    st.error(f"{symbol} chưa có đủ dữ liệu ngày để tính khối lượng bình quân. Chạy `python scripts/fetch_history.py`.")
    st.stop()

qty = order_value / m.last_price
est = estimate_cost(qty, m.adv, m.sigma_daily, m.half_spread_bps, k)
rec_start, rec_end, rec_text = recommend_horizon(est.participation_of_adv)
basket = basket_table(str(DB_PATH), order_value, k, spread_cal.to_json())
ranked = (basket.dropna(subset=["total_cost_bps"]).reset_index(drop=True)
          if "total_cost_bps" in basket else pd.DataFrame())
pos = ranked.index[ranked["symbol"] == symbol] if not ranked.empty else []
rank_share = (pos[0] + 0.5) / len(ranked) if len(pos) else float("nan")
color, tier_label = tier_color(rank_share)

with c_quote:
    with st.container(border=True):
        rank_txt = f"Rẻ thứ {pos[0] + 1}/{len(ranked)} mã trong rổ" if len(pos) else ""
        st.markdown(f"""
<div class="quote-head">
  <div>
    <div class="quote-sym"><b>{symbol}</b>&nbsp;&nbsp;{side} {vn(order_bn, 1)} tỷ đồng, khoảng {vn(round(qty, -2))} cổ phiếu
      ở giá {vn(m.last_price)}đ</div>
    <div class="quote-big" style="color:{color}">{vn(est.total_bps, 1)}<small>bps</small></div>
    <div class="quote-vnd">Chi phí ẩn kỳ vọng khoảng {vn(est.total_value_cost(m.last_price))} đồng</div>
  </div>
  <div style="text-align:right">
    <span class="badge" style="background:{color}1A;color:{color}">{tier_label}</span>
    <div class="quote-sym" style="margin-top:6px">{rank_txt}</div>
  </div>
</div>""", unsafe_allow_html=True)

        # Dải so sánh: vị trí chi phí của lệnh này giữa các mã trong rổ
        if not ranked.empty:
            rs = ranked.assign(share=(ranked.index + 0.5) / len(ranked))
            cols = [tier_color(s)[0] for s in rs["share"]]
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=rs["total_cost_bps"], y=[0] * len(rs), mode="markers",
                                     marker=dict(size=11, color=cols, opacity=0.45, line=dict(width=0)),
                                     text=rs["symbol"], hovertemplate="%{text}: %{x:.1f} bps<extra></extra>"))
            sel = rs[rs["symbol"] == symbol]
            if not sel.empty:
                fig.add_trace(go.Scatter(x=sel["total_cost_bps"], y=[0], mode="markers+text", text=[symbol],
                                         textposition="top center", textfont=dict(size=12, color=INK, family=FONT),
                                         marker=dict(size=18, color=color, line=dict(width=2, color="#fff")),
                                         hoverinfo="skip"))
            plot_layout(fig, height=110, showlegend=False)
            fig.update_layout(margin=dict(l=6, r=6, t=24, b=44))
            fig.update_yaxes(visible=False, range=[-1, 1.4])
            fig.update_xaxes(title=dict(text="Chi phí của cùng lệnh này ở từng mã trong rổ (bps)",
                                        font=dict(size=11, color=MUTED), standoff=6), showgrid=False)
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

        sp_note = {"quote": "đo từ sổ lệnh", "est": "ước lượng từ nến"}.get(m.spread_source, "chưa có")
        st.markdown(f"""
<div class="kpis">
  <div class="kpi"><div class="l">Lệnh so với khối lượng ngày</div><div class="v">{vn(est.participation_of_adv * 100, 2)}%</div>
    <div class="n">{liquidity_tier(est.participation_of_adv)}</div></div>
  <div class="kpi"><div class="l">Spread đang dùng</div><div class="v">{bps(m.spread_bps)}</div>
    <div class="n">{sp_note}</div></div>
  <div class="kpi"><div class="l">Biến động giá ngày</div><div class="v">{vn(m.sigma_daily * 100, 2)}%</div>
    <div class="n">độ lệch chuẩn 20 phiên</div></div>
  <div class="kpi"><div class="l">Giao dịch bình quân</div><div class="v">{vn(m.adv_value / 1e9, 1)} tỷ</div>
    <div class="n">mỗi phiên, 20 phiên gần nhất</div></div>
</div>""", unsafe_allow_html=True)

        # Phân rã chi phí: thanh tỷ lệ hai thành phần
        hs_, im_ = (est.half_spread_bps or 0), (est.impact_bps or 0)
        sh = hs_ / (hs_ + im_) * 100 if (hs_ + im_) > 0 else 50
        st.markdown(f"""
<div class="split"><div style="width:{sh:.1f}%;background:{BRAND}"></div><div style="width:{100 - sh:.1f}%;background:{AMBER}"></div></div>
<div class="split-legend"><span><i style="background:{BRAND}"></i>Nửa spread {bps(est.half_spread_bps)}</span>
<span><i style="background:{AMBER}"></i>Tác động thị trường {bps(est.impact_bps)}</span></div>""", unsafe_allow_html=True)

        bk = latest_book_cost(storage, symbol, side_key, qty)
        if bk is not None:
            r = bk["result"]
            st.markdown(
                f'<div class="advice"><b>Gợi ý:</b> {rec_text} ({rec_start}–{rec_end}).<br>'
                f'Nếu khớp ngay với sổ lệnh lúc {bk["ts"]:%H:%M:%S %d/%m}: khớp được {vn(r.filled_qty)}/{vn(qty)} cổ phiếu '
                f'({vn(r.fill_ratio * 100)}%), giá bình quân {vn(r.avg_price)}đ, '
                f'{"cao" if side_key == "buy" else "thấp"} hơn giá giữa {bps(r.cost_bps)}.</div>',
                unsafe_allow_html=True)
            if r.unfilled_qty > 0:
                st.markdown(f'<div class="warn">Sổ lệnh đang hiển thị không đủ cho {vn(r.unfilled_qty)} cổ phiếu còn lại. '
                            f'Khớp ngay sẽ đẩy giá vượt các mức đang chào. Nên chia lệnh theo lịch bên dưới.</div>',
                            unsafe_allow_html=True)
        else:
            st.markdown(f'<div class="advice"><b>Gợi ý:</b> {rec_text} ({rec_start}–{rec_end}).</div>',
                        unsafe_allow_html=True)

# ================================================================ các thẻ chi tiết
t_sched, t_liq, t_rank, t_valid, t_method = st.tabs(
    ["Lịch chia lệnh", "Thanh khoản trong ngày", f"So sánh {len(symbols)} mã", "Kiểm chứng", "Phương pháp"])

profile = profile_for(storage, symbol)
sched = pd.DataFrame()

with t_sched:
    if profile.empty:
        st.info("Cần ít nhất 3 phiên nến 1 phút để dựng hồ sơ khối lượng. Chạy `python scripts/fetch_history.py`.")
    else:
        sched = vwap_schedule(round(qty / 100) * 100 or 100, profile, start_bin, end_bin)
        req = required_participation(qty, profile, start_bin, end_bin)
        pov = pov_schedule(qty, profile, participation, start_bin, end_bin)
        a, b = st.columns([2.2, 1], gap="medium")
        with a:
            st.markdown(f'<p class="chart-title">Rải {vn(qty)} cổ phiếu {symbol} theo nhịp khối lượng trong phiên</p>',
                        unsafe_allow_html=True)
            fig = go.Figure()
            fig.add_bar(x=sched["bin"], y=sched["qty"], name="Lệnh con theo lịch VWAP", marker_color=BRAND,
                        hovertemplate="%{x}: %{y:,.0f} cp<extra></extra>")
            fig.add_scatter(x=profile["bin"], y=profile["mean_volume"], name="Khối lượng thị trường bình quân",
                            yaxis="y2", mode="lines+markers", line=dict(color=AMBER, width=2), marker=dict(size=5))
            plot_layout(fig, height=360)
            fig.update_layout(yaxis=dict(title="Cổ phiếu", rangemode="tozero", tickformat="~s"),
                              yaxis2=dict(overlaying="y", side="right", showgrid=False, rangemode="tozero",
                                          tickformat=".2s", title="Khối lượng thị trường"),
                              legend=dict(y=1.02, yanchor="bottom"), margin=dict(l=10, r=10, t=20, b=10))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        with b:
            st.metric("Tỷ lệ tham gia cần thiết", f"{vn(req * 100, 1)}%",
                      help="Khối lượng lệnh chia cho tổng khối lượng thị trường kỳ vọng trong khung đã chọn")
            if req > participation:
                left = float(pov["remaining"].iloc[-1]) if not pov.empty else qty
                st.markdown(f'<div class="warn">Với giới hạn {vn(participation * 100)}% mỗi khung, hết thời gian còn khoảng '
                            f'<b>{vn(left)}</b> cổ phiếu chưa thực hiện. Nên kéo dài sang phiên sau hoặc giao dịch thỏa thuận.</div>',
                            unsafe_allow_html=True)
            else:
                st.markdown(f'<div class="advice">Giới hạn {vn(participation * 100)}% mỗi khung đủ để hoàn tất trong '
                            f'{start_bin}–{end_bin}.</div>', unsafe_allow_html=True)
            show = sched.assign(share=sched["share"] * 100)[["bin", "share", "qty"]]
            st.dataframe(show, hide_index=True, width="stretch", height=300, column_config={
                "bin": st.column_config.TextColumn("Khung"),
                "share": st.column_config.NumberColumn("% khối lượng", format="%.1f%%"),
                "qty": st.column_config.NumberColumn("Số cổ phiếu", format="localized")})

with t_liq:
    a, b = st.columns([1.4, 1], gap="medium")
    with a:
        hm = spread_heatmap(storage, symbol)
        if hm.empty:
            st.info("Chưa có sổ lệnh của mã này. Bản đồ spread sẽ hiện sau phiên thu realtime đầu tiên.")
        else:
            st.markdown(f'<p class="chart-title">Spread {symbol} theo khung 15 phút (bps)</p>', unsafe_allow_html=True)
            fig = go.Figure(go.Heatmap(z=hm.values, x=list(hm.columns), y=[str(d) for d in hm.index],
                                       colorscale=[[0, "#E8F1FB"], [0.5, "#5B8FD1"], [1, BRAND]],
                                       colorbar=dict(title="bps", thickness=10),
                                       hovertemplate="%{y} %{x}: %{z:.1f} bps<extra></extra>"))
            plot_layout(fig, height=max(240, 34 * len(hm) + 100))
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    with b:
        if not profile.empty:
            st.markdown('<p class="chart-title">Tỷ trọng khối lượng trong ngày</p>', unsafe_allow_html=True)
            fig = go.Figure(go.Bar(x=profile["bin"], y=profile["share"] * 100, marker_color=BRAND,
                                   hovertemplate="%{x}: %{y:.1f}%<extra></extra>"))
            plot_layout(fig, height=300)
            fig.update_yaxes(title="% khối lượng ngày")
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.caption("Khung 14:30 gồm khớp lệnh ATC. Spread chỉ tính trong khớp lệnh liên tục.")

with t_rank:
    if ranked.empty:
        st.info("Chưa có mã nào đủ dữ liệu để so sánh.")
    else:
        view = ranked[["symbol", "last_price", "adv_value_bn", "q_over_adv_pct", "spread_bps", "spread_source",
                       "half_spread_bps", "impact_bps", "total_cost_bps"]].copy()
        view.insert(1, "board", view["symbol"].map(boards))
        st.dataframe(view, hide_index=True, width="stretch", height=520, column_config={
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
        st.caption(f"Cùng lệnh {side.lower()} {vn(order_bn, 1)} tỷ đồng, sắp xếp từ rẻ đến đắt. {k_note}.")

with t_valid:
    v1, v2, v3 = st.tabs(["Mô phỏng một phiên", "Kiểm tra ngoài mẫu", "Spread ước lượng và thật"])
    with v1:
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
    with v2:
        if st.button("Chạy kiểm tra cho cả rổ", type="primary"):
            with st.spinner("Đang chạy…"):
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
                    fig = go.Figure()
                    fig.add_bar(x=sv["symbol"], y=sv["scheduled_abs_mean_bps"], name="Rải theo lịch VWAP", marker_color=GREEN)
                    fig.add_bar(x=sv["symbol"], y=sv["lumped_abs_mean_bps"], name="Dồn lệnh đầu phiên", marker_color="#B8C2CF")
                    st.markdown('<p class="chart-title">Độ lệch tuyệt đối so với VWAP ngày, lệnh bằng 2% khối lượng ngày (bps)</p>',
                                unsafe_allow_html=True)
                    plot_layout(fig, height=360, barmode="group")
                    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
                    st.caption(f"Rải theo lịch tốt hơn ở {(sv.scheduled_abs_mean_bps < sv.lumped_abs_mean_bps).sum()}/{len(sv)} mã "
                               f"(trung bình {bps(sv.scheduled_abs_mean_bps.mean())} so với {bps(sv.lumped_abs_mean_bps.mean())}).")
    with v3:
        pairs = paired_observations(storage)
        if pairs.empty:
            st.info("Chưa có phiên nào đủ sổ lệnh (từ 300 bản ghi mỗi mã trong khớp lệnh liên tục). "
                    "Kết quả sẽ có sau phiên thu realtime đầu tiên.")
        else:
            st.dataframe(accuracy_table(pairs).round(2), hide_index=True, width="stretch")
            fig = go.Figure(go.Scatter(x=pairs["real_bps"], y=pairs["est_bps"], mode="markers",
                                       marker=dict(color=BRAND, size=8, opacity=0.7),
                                       text=pairs["symbol"] + " " + pairs["trading_date"].astype(str),
                                       hovertemplate="%{text}<br>thật %{x:.1f} bps, ước lượng %{y:.1f} bps<extra></extra>"))
            mx = float(max(pairs["real_bps"].max(), pairs["est_bps"].max()))
            fig.add_shape(type="line", x0=0, y0=0, x1=mx, y1=mx, line=dict(dash="dash", color=MUTED))
            st.markdown('<p class="chart-title">Mỗi điểm là một mã trong một phiên; đường chéo là ước lượng đúng</p>',
                        unsafe_allow_html=True)
            plot_layout(fig, height=380)
            fig.update_xaxes(title="Spread thật (bps)")
            fig.update_yaxes(title="Spread ước lượng (bps)")
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})

with t_method:
    st.markdown(f"""
**Chi phí kỳ vọng = nửa spread + tác động thị trường**

- **Spread** = (giá chào bán tốt nhất − giá chào mua tốt nhất) / giá giữa × 10.000, trung bình theo thời gian trong khớp lệnh liên tục.
  Mã chưa có sổ lệnh dùng ước lượng từ nến 1 phút: max(1 bước giá, Abdi & Ranaldo 2017), nhân hệ số hiệu chỉnh đo từ các phiên có sổ lệnh.
- **Tác động thị trường** (Almgren và cộng sự, 2005) = k × biến động ngày × √(khối lượng lệnh / khối lượng bình quân ngày) × 10.000.
  Đang dùng {k_note}.
- **Lịch VWAP** chia lệnh theo tỷ trọng khối lượng median của từng khung 15 phút trong các phiên trước. **Giới hạn tham gia** chặn
  mỗi lệnh con không vượt tỷ lệ đã chọn của khối lượng thị trường.
- **Ngưỡng quy mô lệnh** (Kissell, 2013): dưới 1% khối lượng ngày là nhỏ, 1–5% vừa, 5–20% lớn, trên 20% rất lớn.
- **Màu chi phí** theo vị trí trong rổ: một phần ba rẻ nhất màu xanh, giữa màu vàng, một phần ba đắt nhất màu đỏ.

**Giới hạn**

- HOSE chỉ công bố 3 mức giá nên chỉ đo được thanh khoản nhìn thấy. Lệnh ẩn, thỏa thuận và lô lẻ nằm ngoài mô hình.
- Spread ước lượng từ nến có sai số, lớn hơn ở mã ít giao dịch.
- Mô phỏng dùng dữ liệu quá khứ, không gồm phản ứng của thị trường với chính lệnh của bạn.
""")

st.markdown('<div class="footer">Dữ liệu: SSI FastConnect v3. Công cụ phân tích phục vụ học tập, không phải khuyến nghị đầu tư '
            'và không đặt lệnh thật.</div>', unsafe_allow_html=True)
