"""Bọc SDK chính thức `ssi-sdk` (SSI FastConnect v3, https://developers.ssi.com.vn).

- login():        lấy access token. Dữ liệu lịch sử KHÔNG cần OTP; streaming CẦN OTP
                  (SMS/email hoặc Smart OTP duyệt trên app iBoard).
- fetch_ohlc():   nến OHLC (1 phút / 1 ngày) qua REST, tự phân trang, giới hạn 4 req/s,
                  thử lại tối đa 3 lần (độ trễ tăng dần) khi gặp 429 / 5xx / mất mạng.
- run_stream():   nhận tin realtime trade + quote qua WebSocket; SDK tự kết nối lại,
                  wrapper ghi log mọi sự kiện kết nối và dừng theo giờ.
- resolve_universe(): biến SYMBOLS (mã lẻ + tên rổ chỉ số như VN30) thành danh sách mã đã kiểm tra,
                  rồi CHỐT vào data_sample/universe.json để rổ không đổi giữa các phiên thu.

Lưu ý của SSI: mỗi API key chỉ có MỘT phiên đăng nhập hoạt động — đăng nhập ở tiến trình
khác (vd. chạy fetch_history khi collector đang chạy) sẽ làm token cũ mất hiệu lực.
"""
from __future__ import annotations

import dataclasses
import json
import logging
import threading
import time
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from .config import REST_RATE_LIMIT, Settings
from .security import install_log_redaction, register_secret, with_retry, write_private

log = logging.getLogger(__name__)
install_log_redaction()   # mọi log của tiến trình (kể cả SDK) được che khóa API / token trước khi in

MessageHandler = Callable[[str, dict], None]  # (loại tin, nội dung dạng dict)


# ---------------------------------------------------------------- tiện ích thuần (có test)
def sdk_date(d: date) -> str:
    """Định dạng ngày theo SDK v3: YYYY/MM/DD."""
    return d.strftime("%Y/%m/%d")


def to_plain(obj: Any) -> Any:
    """Chuyển model của SDK (dataclass, Enum, list…) thành kiểu Python thuần để lưu/ghi log."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return {f.name: to_plain(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, dict):
        return {k: to_plain(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_plain(v) for v in obj]
    return obj


def message_kind(msg: Any) -> str:
    """'trade' | 'quote' | 'other' — dựa trên tên lớp model của SDK (TradeMessage, QuoteMessage)."""
    name = type(msg).__name__.lower()
    if name.startswith("trade"):
        return "trade"
    if name.startswith("quote"):
        return "quote"
    return "other"


def is_stock_symbol(code: str) -> bool:
    """Mã cổ phiếu VN gồm đúng 3 chữ cái (loại chứng quyền, ETF, trái phiếu…)."""
    return len(code) == 3 and code.isalpha()


def split_tokens(tokens: list[str]) -> tuple[list[str], list[str]]:
    """Tách SYMBOLS thành (tên rổ chỉ số, mã lẻ). Mã lẻ = 3 chữ cái; còn lại coi là rổ (VN30, HNX30…)."""
    indexes, tickers = [], []
    for t in tokens:
        t = t.strip().upper()
        if not t:
            continue
        (tickers if is_stock_symbol(t) else indexes).append(t)
    return list(dict.fromkeys(indexes)), list(dict.fromkeys(tickers))


# ---------------------------------------------------------------- đăng nhập
def _sdk():
    try:
        import ssi_sdk  # noqa: PLC0415
    except ImportError as exc:  # pragma: no cover
        raise RuntimeError("Thiếu gói ssi-sdk: pip install -r requirements.txt") from exc
    return ssi_sdk


def _fmt_epoch(sec: float) -> str:
    return datetime.fromtimestamp(sec).strftime("%d/%m/%Y %H:%M") if sec else "không rõ"


def token_summary(token) -> str:
    """Mô tả hạn token (không in giá trị token)."""
    return (f"access token hết hạn {_fmt_epoch(getattr(token, 'expires_at', 0))}, "
            f"refresh token hết hạn {_fmt_epoch(getattr(token, 'refresh_token_expires_at', 0))}")


def _save_token(path: Path | None, token, with_otp: bool) -> None:
    if path is None or token is None:
        return
    data = {f.name: getattr(token, f.name) for f in dataclasses.fields(token)}
    register_secret(data.get("access_token"), data.get("refresh_token"))
    write_private(path, json.dumps({"otp": with_otp, "token": data}))   # ghi nguyên tử, quyền 0600


FRESH_MARGIN_S = 600   # làm mới access token khi còn dưới 10 phút


def _seconds_left(token) -> float:
    return float(getattr(token, "expires_at", 0) or 0) - time.time()


def keep_fresh(auth, token_path: Path | None = None, margin_s: int = FRESH_MARGIN_S) -> None:
    """Gia hạn access token trước khi hết (REST của SDK không tự làm mới như streaming).

    Dùng refresh token của CÙNG phiên → không cần OTP, không làm rớt phiên. Lưu token mới lại.
    """
    if auth.token is not None and _seconds_left(auth.token) >= margin_s:
        return
    auth.refresh()
    otp = False
    if token_path is not None and Path(token_path).exists():
        try:
            otp = bool(json.loads(Path(token_path).read_text(encoding="utf-8")).get("otp"))
        except Exception:  # noqa: BLE001
            pass
    _save_token(Path(token_path) if token_path else None, auth.token, otp)
    log.info("Đã gia hạn phiên — %s.", token_summary(auth.token))


def is_auth_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "401" in msg or "token expired" in msg or "tokenexpired" in msg


def _restore_token(sdk_auth, path: Path | None, need_otp: bool) -> bool:
    """Nạp token đã lưu; làm mới nếu access token hết hạn. True nếu dùng được (không cần đăng nhập lại)."""
    if path is None or not Path(path).exists():
        return False
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        if need_otp and not saved.get("otp"):
            return False                       # token không-OTP không dùng được cho streaming
        from ssi_sdk.models.auth import Token  # noqa: PLC0415
        register_secret(saved["token"].get("access_token"), saved["token"].get("refresh_token"))
        sdk_auth.set_token(Token(**saved["token"]))
        if sdk_auth.is_token_expired or _seconds_left(sdk_auth.token) < FRESH_MARGIN_S:
            if not sdk_auth.can_refresh:
                return False
            sdk_auth.refresh()                  # gia hạn cùng phiên — không cần OTP
            _save_token(Path(path), sdk_auth.token, bool(saved.get("otp")))
        log.info("Dùng lại phiên đăng nhập đã lưu (%s).", token_summary(sdk_auth.token))
        return True
    except Exception as exc:  # noqa: BLE001 — token hỏng/hết hạn → đăng nhập lại
        log.warning("Không dùng lại được token đã lưu: %s", exc)
        return False


def login(settings: Settings, with_otp: bool = False, otp_input: Callable[[str], str] = input,
          token_path: Path | None = None, otp_wait_minutes: int = 30):
    """Trả về ssi_sdk.Auth đã xác thực.

    with_otp=False: đủ cho nến OHLC.  with_otp=True: cần cho streaming.
    token_path: nếu có, ưu tiên DÙNG LẠI phiên đã lưu (refresh token) để khỏi nhập OTP và để không
    tạo phiên mới làm mất hiệu lực phiên đang chạy (SSI chỉ cho 1 phiên/API key). Token mới được lưu lại.
    """
    if not settings.has_credentials:
        raise RuntimeError("Thiếu SSI_API_KEY / SSI_API_SECRET trong .env")
    register_secret(settings.api_key, settings.api_secret)
    sdk = _sdk()
    cfg = sdk.Config(api_key=settings.api_key, api_secret=settings.api_secret,
                     rate_limit_per_second=REST_RATE_LIMIT, log_level="WARNING",
                     otp_poll_max_wait_ms=otp_wait_minutes * 60_000)
    auth = sdk.Auth(cfg)
    if _restore_token(auth, token_path, with_otp):
        return auth

    if not with_otp:
        auth.authenticate()
    else:
        deadline = time.time() + otp_wait_minutes * 60
        attempt = 0
        while True:
            attempt += 1
            resp = auth.request_otp_typed()
            if not resp.transaction_id:                       # OTP SMS/email: nhập tay
                code = otp_input(f"Nhập mã OTP ({resp.message or 'SMS/email'}): ").strip()
                auth.authenticate(otp=code)
                break
            print(f">>> [{datetime.now():%H:%M:%S}] Lần {attempt}: mở app iBoard và DUYỆT yêu cầu đăng nhập "
                  f"(Smart OTP) trong ~5 phút. Hết hạn sẽ tự gửi lại, tối đa tới "
                  f"{datetime.fromtimestamp(deadline):%H:%M}.")
            try:
                auth.ensure_authenticated(transaction_id=resp.transaction_id, poll_max_retries=55)  # ~4,5 phút
                break
            except Exception as exc:  # noqa: BLE001 — chưa duyệt kịp / giao dịch OTP hết hạn
                if time.time() >= deadline:
                    raise
                log.warning("Chưa được duyệt (%s) — gửi lại yêu cầu Smart OTP.", exc)
    _save_token(token_path, auth.token, with_otp)
    log.info("Đăng nhập SSI%s thành công — %s.", " có OTP" if with_otp else "", token_summary(auth.token))
    return auth


def fetch_daily_vwap(auth, symbol: str, from_date: date, to_date: date) -> list[dict]:
    """VWAP chính thức theo ngày (securitiesSummary.average_price) → [{symbol, trading_date(raw), vwap}]."""
    md = _sdk().Data(auth).market_data
    rows = with_retry(lambda: md.get_securities_summary_historical(symbol, sdk_date(from_date), sdk_date(to_date)),
                      what=f"VWAP {symbol}", log=log)
    return [{"symbol": r.symbol, "trading_date": r.trading_date, "vwap": r.average_price} for r in rows]


# ---------------------------------------------------------------- REST: nến OHLC
def fetch_ohlc(auth, symbol: str, timeframe: str, from_date: date, to_date: date) -> list[dict]:
    """timeframe ∈ {'1m', '1d'}. Trả về list dict (symbol, trading_date, open_price, …), cũ → mới."""
    sdk = _sdk()
    from ssi_sdk.enums.timeframe import Timeframe  # noqa: PLC0415

    tf = {"1m": Timeframe.MINUTE_1, "1d": Timeframe.DAY_1}[timeframe]
    md = sdk.Data(auth).market_data
    bars = with_retry(lambda: md.get_ohlc_all(symbol, tf, sdk_date(from_date), sdk_date(to_date),
                                              size=1000, ascending=True),
                      what=f"nến {timeframe} {symbol}", log=log)
    return [to_plain(b) for b in bars]


def market_data(auth):
    return _sdk().Data(auth).market_data


# ---------------------------------------------------------------- Rổ mã theo dõi
def resolve_universe(md, tokens: list[str], cache_path: Path, refresh: bool = False) -> list[str]:
    """Trả về danh sách mã cổ phiếu từ SYMBOLS.

    - Tên rổ (VN30, HNX30, …) → lấy thành phần hiện hành từ SSI (chỉ giữ cổ phiếu 3 chữ cái).
    - Mã lẻ → kiểm tra còn tồn tại trên SSI; mã không tìm thấy bị bỏ và ghi lại trong `dropped`.
    - Kết quả được CHỐT vào `cache_path`; các lần sau dùng lại nguyên rổ (kể cả khi VN30 đổi
      thành phần) cho tới khi SYMBOLS thay đổi hoặc gọi với refresh=True.
    """
    cache_path = Path(cache_path)
    if cache_path.exists() and not refresh:
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if cached.get("tokens") == tokens:
            return cached["symbols"]

    indexes, tickers = split_tokens(tokens)
    info: dict[str, dict] = {}
    for idx in indexes:
        members = md.get_securities_info_by_index(idx)
        if not members:
            log.warning("Không lấy được thành phần rổ %s", idx)
        for m in members:
            sym = str(m.symbol).upper()
            if is_stock_symbol(sym) and sym not in info:
                info[sym] = {"board": to_plain(m.board), "source": idx}
    dropped = []
    for t in tickers:
        if t in info:
            continue
        m = md.get_securities_info(t)
        if m is None:
            log.warning("Bỏ mã %s: không tìm thấy trên SSI", t)
            dropped.append(t)
            continue
        info[t] = {"board": to_plain(m.board), "source": "thủ công"}

    symbols = list(info)
    if not symbols:
        raise RuntimeError(f"SYMBOLS={tokens} không cho ra mã hợp lệ nào")
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps({
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "tokens": tokens, "symbols": symbols, "dropped": dropped, "info": info,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    log.info("Đã chốt rổ %d mã (bỏ %d) vào %s", len(symbols), len(dropped), cache_path.name)
    return symbols


# ---------------------------------------------------------------- Streaming
class StreamFailed(RuntimeError):
    """SDK báo trạng thái kết nối 'failed': không tự kết nối lại được (vd. phiên cần OTP mới)."""


def connection_state(evt: Any) -> str:
    """Trạng thái của ConnectionEvent: connected / reconnected / disconnected / failed ('' nếu không rõ)."""
    st = getattr(evt, "state", None)
    if st is None and isinstance(evt, dict):
        st = evt.get("state")
    return str(st or "").lower()


def run_stream(auth, symbols: list[str], handler: MessageHandler,
               until: Callable[[], bool], on_event: Callable[[str, str], None] | None = None,
               token_path: Path | None = None, stop: threading.Event | None = None) -> None:
    """Đăng ký trade + quote cho `symbols`, gọi handler(kind, dict) cho mỗi tin.

    Dừng khi until() đúng hoặc khi `stop` được bật (bên giám sát yêu cầu dừng).
    Sự kiện kết nối được ghi qua on_event: 'connection' (mọi trạng thái), 'data_gap' (thời gian mất kết nối,
    ghi khi nối lại). Nếu SDK báo 'failed' → dừng vòng chờ ngay và ném StreamFailed, thay vì chờ tới giờ đóng
    cửa với một kết nối đã chết.
    """
    halt = stop if stop is not None else threading.Event()
    failure: dict[str, str] = {}
    down_since: list[float | None] = [None]
    sdk = _sdk()
    stream = sdk.Stream(auth)
    svc = stream.streaming

    # Giữ lại khung tin gốc của server để chẩn đoán/khôi phục trường mà model SDK đọc thiếu
    import ssi_sdk.services.streaming as _sm  # noqa: PLC0415
    if not getattr(_sm._parse_data_message, "_keeps_raw", False):
        _orig = _sm._parse_data_message

        def _parse_keep_raw(frame):
            m = _orig(frame)
            try:
                m._raw = frame.get("data", frame) if isinstance(frame, dict) else frame
            except AttributeError:
                pass
            return m
        _parse_keep_raw._keeps_raw = True
        _sm._parse_data_message = _parse_keep_raw

    def _on_data(msg):
        kind = message_kind(msg)
        if kind != "other":
            plain = to_plain(msg)
            raw = getattr(msg, "_raw", None)
            if isinstance(raw, dict):
                plain["_raw"] = raw
            handler(kind, plain)

    def _on_conn(evt):
        text = str(to_plain(evt))
        state = connection_state(evt)
        log.warning("Sự kiện kết nối: %s", text)
        if on_event:
            on_event("connection", text)
        if state == "disconnected":
            down_since[0] = time.monotonic()
        elif state in ("reconnected", "connected") and down_since[0] is not None:
            gap = time.monotonic() - down_since[0]
            down_since[0] = None
            if on_event:
                on_event("data_gap", f"seconds={gap:.1f}")
        elif state == "failed":
            failure["error"] = str(getattr(evt, "error", None) or text)
            if on_event:
                on_event("stream_failed", failure["error"])
            halt.set()

    svc.on_data = _on_data
    try:
        svc.on_connection = _on_conn
    except AttributeError:  # phiên bản SDK cũ không có callback này
        pass

    svc.connect()
    svc.subscribe_symbol_trade(symbols)
    svc.subscribe_symbol_quote(symbols)
    log.info("Đã đăng ký trade + quote cho %d mã.", len(symbols))
    last_access = getattr(auth.token, "access_token", None)
    try:
        # Chỉ ngủ bằng Event.wait (không gọi svc.wait/join luồng của SDK): vòng lặp luôn quay lại kiểm tra giờ dừng.
        while not until() and not halt.wait(2.0):
            # SDK tự gia hạn token khi streaming; lưu lại ngay để token.json luôn giữ refresh token MỚI NHẤT.
            # (SSI thu hồi cả phiên nếu một refresh token cũ bị dùng lại.)
            cur = getattr(auth.token, "access_token", None)
            if token_path is not None and cur and cur != last_access:
                _save_token(Path(token_path), auth.token, True)
                last_access = cur
                log.info("Đã lưu token mới sau khi gia hạn — %s.", token_summary(auth.token))
    finally:
        svc.disconnect()
        log.info("Đã ngắt kết nối streaming.")
    if failure:
        raise StreamFailed(failure["error"])
