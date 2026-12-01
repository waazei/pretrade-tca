"""Chuẩn hóa dữ liệu SSI FastConnect v3 → bản ghi sạch để lưu SQLite.

Xử lý theo yêu cầu đề bài:
- thiếu trường / sai kiểu  → ép kiểu an toàn (None nếu không đọc được, NaN/Inf cũng coi là thiếu); tin vô nghĩa → bỏ
- giá trị bất thường       → giá ≤ 0, khối lượng âm, nến có High < Low hoặc Open/Close nằm ngoài [Low, High] → bỏ
- thời gian                → mọi định dạng server gửi (epoch, chuỗi ngày giờ, chỉ giờ) → ISO +07:00
- trùng lặp                → băm nội dung (msg_hash) làm khóa UNIQUE trong DB
- đến muộn                 → so thời điểm tin với lúc nhận, trả `late_seconds` để cảnh báo
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pandas as pd

from ssi_api.config import VN_TZ

TZ = ZoneInfo(VN_TZ)
DEPTH = 10

# Theo thứ tự ưu tiên của SDK ssi-sdk (utils/converter.py): server có endpoint trả MM/DD/YYYY.
_DT_FORMATS = (
    "%Y/%m/%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S.%f", "%d/%m/%Y %H:%M:%S.%f",   # tin khớp lệnh có mili-giây
    "%Y/%m/%d %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d/%m/%Y %H:%M:%S",
    "%Y/%m/%d %H:%M", "%Y-%m-%d %H:%M",
    "%Y/%m/%d", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y",
)
_TIME_FORMATS = ("%H:%M:%S", "%H:%M", "%H:%M:%S.%f")


def now_vn() -> datetime:
    return datetime.now(TZ)


def to_float(x: Any) -> float | None:
    if x is None or x == "" or isinstance(x, bool):
        return None
    try:
        v = float(str(x).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None      # "nan", "inf" → coi như thiếu


def parse_any_ts(value: Any, default_day: date | None = None) -> datetime | None:
    """Đọc thời điểm ở mọi dạng server có thể gửi → datetime múi giờ Asia/Ho_Chi_Minh.

    - epoch giây / mili-giây (số hoặc chuỗi số)
    - chuỗi ISO, 'YYYY/MM/DD HH:MM:SS', 'DD/MM/YYYY', …
    - chỉ có giờ 'HH:MM:SS' → ghép với `default_day` (mặc định: hôm nay giờ VN)
    Kết quả lệch vào tương lai > 1 ngày, hoặc epoch quá lớn không đổi được, bị coi là sai định dạng → None.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=TZ)
        return dt.astimezone(TZ)
    s = str(value).strip()
    num = to_float(s)
    if num is not None and num > 1e9:  # epoch
        secs = num / 1000 if num > 1e12 else num
        try:
            dt_epoch = datetime.fromtimestamp(secs, tz=TZ)
        except (OverflowError, OSError, ValueError):   # epoch quá lớn / ngoài phạm vi hệ điều hành
            return None
        return None if dt_epoch > now_vn() + timedelta(days=1) else dt_epoch

    dt: datetime | None = None
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        for fmt in _DT_FORMATS:
            try:
                dt = datetime.strptime(s, fmt)
                break
            except ValueError:
                continue
    if dt is None:
        for fmt in _TIME_FORMATS:
            try:
                t = datetime.strptime(s, fmt).time()
                day = default_day or now_vn().date()
                dt = datetime.combine(day, t)
                break
            except ValueError:
                continue
    if dt is None:
        return None
    dt = dt.replace(tzinfo=TZ) if dt.tzinfo is None else dt.astimezone(TZ)
    if dt > now_vn() + timedelta(days=1):
        return None
    return dt


def msg_hash(symbol: str, ts_iso: str, payload: dict) -> str:
    """Băm nội dung để khử trùng (bỏ qua thời điểm nhận)."""
    body = json.dumps({k: v for k, v in sorted(payload.items()) if k != "received_at"},
                      ensure_ascii=False, default=str)
    return hashlib.sha1(f"{symbol}|{ts_iso}|{body}".encode("utf-8")).hexdigest()


def _finish(rec: dict, ts: datetime) -> dict:
    received = now_vn()
    rec["received_at"] = received.isoformat()
    rec["msg_hash"] = msg_hash(rec["symbol"], rec["ts"], rec)
    rec["late_seconds"] = (received - ts).total_seconds()  # không lưu DB, dùng để cảnh báo
    return rec


# ------------------------------------------------------------------ streaming: quote
def normalize_quote(msg: dict) -> dict | None:
    """QuoteMessage v3: symbol, trading_time, bid_prices[], bid_volumes[], ask_prices[], ask_volumes[]."""
    symbol = (msg.get("symbol") or "").strip().upper()
    ts = parse_any_ts(msg.get("trading_time"))
    if not symbol or ts is None:
        return None
    rec: dict[str, Any] = {"symbol": symbol, "ts": ts.isoformat(), "trading_date": ts.date().isoformat()}
    sides = {"bid": (msg.get("bid_prices") or [], msg.get("bid_volumes") or []),
             "ask": (msg.get("ask_prices") or [], msg.get("ask_volumes") or [])}
    for side, (pxs, vols) in sides.items():
        for i in range(DEPTH):
            px = to_float(pxs[i]) if i < len(pxs) else None
            vol = to_float(vols[i]) if i < len(vols) else None
            rec[f"{side}_px{i + 1}"] = px if px and px > 0 else None
            rec[f"{side}_vol{i + 1}"] = vol if px and px > 0 else None
    if rec["bid_px1"] is None and rec["ask_px1"] is None:
        return None
    return _finish(rec, ts)


def _first_num(d: dict, keys: tuple) -> float | None:
    """Giá trị số dương đầu tiên trong các khóa dự phòng (khung tin gốc của server)."""
    for k in keys:
        v = to_float(d.get(k))
        if v and v > 0:
            return v
    return None


# ------------------------------------------------------------------ streaming: trade
def normalize_trade(msg: dict) -> dict | None:
    """TradeMessage v3: symbol, trading_time, price, quantity, side, total_volume, avg.
    Giá dạng chữ ('ATO'/'ATC') → None; tin không có giá lẫn khối lượng → bỏ."""
    raw = msg.get("_raw") or {}
    symbol = (msg.get("symbol") or raw.get("s") or "").strip().upper()
    ts = parse_any_ts(msg.get("trading_time") or raw.get("t"))
    if not symbol or ts is None:
        return None
    price = to_float(msg.get("price")) or _first_num(raw, ("p", "lp", "mp", "price", "lastPrice"))
    qty = to_float(msg.get("quantity")) or _first_num(raw, ("q", "lv", "mq", "vol", "lastVol", "quantity"))
    if not price or price <= 0 or not qty or qty <= 0:
        return None
    rec = {
        "symbol": symbol, "ts": ts.isoformat(), "trading_date": ts.date().isoformat(),
        "last_price": price, "last_vol": qty,
        "total_vol": to_float(msg.get("total_volume")),
        "avg_price": to_float(msg.get("avg")),
        "side": str(msg.get("side") or "U"),
    }
    return _finish(rec, ts)


# ------------------------------------------------------------------ REST: OHLC
def normalize_bar(row: dict) -> dict | None:
    """OHLCData v3: symbol, trading_date, open_price, high_price, low_price, close_price, volume, value."""
    symbol = (row.get("symbol") or "").strip().upper()
    ts = parse_any_ts(row.get("trading_date"))
    close = to_float(row.get("close_price"))
    if not symbol or ts is None or not close or close <= 0:
        return None
    o, h, lo = (to_float(row.get(k)) for k in ("open_price", "high_price", "low_price"))
    if any(x is not None and x < 0 for x in (o, h, lo)):
        return None                                   # giá âm → tin hỏng
    o, h, lo = (x if x else None for x in (o, h, lo))  # 0 = server không gửi → coi là thiếu
    if not _ohlc_consistent(o, h, lo, close):
        return None
    volume, value = to_float(row.get("volume")), to_float(row.get("value"))
    if (volume is not None and volume < 0) or (value is not None and value < 0):
        return None
    return {
        "symbol": symbol, "ts": ts.isoformat(), "trading_date": ts.date().isoformat(),
        "open": o, "high": h, "low": lo, "close": close, "volume": volume, "value": value,
    }


def _ohlc_consistent(o: float | None, h: float | None, lo: float | None, c: float) -> bool:
    """High ≥ Low, High ≥ Open/Close, Low ≤ Open/Close với các trường có mặt (sai số làm tròn 1e-9)."""
    eps = 1e-9
    body = [x for x in (o, c) if x is not None]
    if h is not None and lo is not None and h + eps < lo:
        return False
    if h is not None and any(h + eps < x for x in body):
        return False
    if lo is not None and any(lo - eps > x for x in body):
        return False
    return True


def normalize_daily(row: dict) -> dict | None:
    bar = normalize_bar(row)
    if bar is None:
        return None
    bar.pop("ts")
    return bar


def normalize_vwap(row: dict) -> dict | None:
    """securitiesSummary: {symbol, trading_date, vwap} → ngày chuẩn hóa; giá ≤ 0 → bỏ."""
    symbol = (row.get("symbol") or "").strip().upper()
    ts = parse_any_ts(row.get("trading_date"))
    vwap = to_float(row.get("vwap"))
    if not symbol or ts is None or not vwap or vwap <= 0:
        return None
    return {"symbol": symbol, "trading_date": ts.date().isoformat(), "vwap": vwap}


# ------------------------------------------------------------------ DataFrame
def clean_frame(df: pd.DataFrame, ts_col: str = "ts") -> pd.DataFrame:
    """ts → datetime múi giờ VN, sắp xếp, bỏ dòng trùng."""
    if df.empty:
        return df
    out = df.copy()
    out[ts_col] = pd.to_datetime(out[ts_col], utc=True, format="ISO8601").dt.tz_convert(VN_TZ)
    out = out.sort_values([c for c in ("symbol", ts_col) if c in out.columns]).drop_duplicates()
    return out.reset_index(drop=True)
