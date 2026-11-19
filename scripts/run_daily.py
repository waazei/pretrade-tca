"""Tác vụ hằng ngày (Task Scheduler gọi lúc 08:40, thứ 2–6 — xem scripts/schedule_windows.ps1):

1. Đăng nhập có OTP (ưu tiên dùng lại phiên đã lưu → thường KHÔNG cần OTP lại)
2. Thu sổ lệnh + khớp lệnh realtime tới --until (mặc định 15:05)
3. Sau giờ đóng cửa: kéo nến/VWAP lịch sử bằng CÙNG phiên → tính spread theo ngày → xuất mẫu dữ liệu
Nếu OTP không được duyệt kịp hoặc streaming lỗi: bỏ qua bước 2, vẫn làm bước 3 sau --until.
Nhật ký: logs/run_daily_YYYYMMDD.log và bảng collector_log.

Chạy tay:  python scripts/run_daily.py [--until 15:05] [--otp-wait 180] [--intraday-days 7]
"""
import argparse
import logging
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import _bootstrap  # noqa: F401
from _bootstrap import ROOT

from analytics.spread_model import load_boards, update_spread_daily
from data.collector import Collector, run_supervised
from data.historical import fetch_history
from data.storage import Storage
from ssi_api.client import keep_fresh, login, market_data, resolve_universe, token_summary
from ssi_api.config import LOG_DIR, TOKEN_PATH, VN_TZ, get_settings

log = logging.getLogger("run_daily")
TZ = ZoneInfo(VN_TZ)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--until", default="15:05", help="giờ dừng thu realtime (HH:MM, giờ VN)")
    ap.add_argument("--otp-wait", type=int, default=180, help="số phút chờ duyệt Smart OTP")
    ap.add_argument("--intraday-days", type=int, default=7, help="số ngày nến 1 phút kéo bổ sung")
    args = ap.parse_args()
    hh, mm = (int(x) for x in args.until.split(":"))

    LOG_DIR.mkdir(exist_ok=True)
    fh = logging.FileHandler(LOG_DIR / f"run_daily_{datetime.now(TZ):%Y%m%d}.log", encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(fh)

    def after_close() -> bool:
        now = datetime.now(TZ)
        return (now.hour, now.minute) >= (hh, mm)

    now = datetime.now(TZ)
    if now.weekday() >= 5:
        log.info("Hôm nay là cuối tuần — không có phiên giao dịch.")
        return

    s = get_settings()
    storage = Storage(s.db_path)
    auth, symbols = None, None

    # ---- 1–2. Realtime (cần OTP; bỏ qua nếu đã quá giờ dừng)
    if not after_close():
        try:
            auth = login(s, with_otp=True, token_path=TOKEN_PATH, otp_wait_minutes=args.otp_wait)
            symbols = resolve_universe(market_data(auth), s.symbol_tokens, s.universe_path)
            log.info("Thu realtime %d mã tới %s", len(symbols), args.until)
            run_supervised(Collector(storage), auth, symbols, after_close, token_path=TOKEN_PATH)
        except Exception as exc:  # noqa: BLE001 — OTP không được duyệt, mất mạng…
            log.error("Không thu được realtime hôm nay: %s", exc)
            storage.log_event("realtime_skipped", str(exc))

    # ---- 3. Sau đóng cửa: lịch sử + spread + mẫu
    while not after_close():
        time.sleep(60)
    if auth is None:
        auth = login(s, token_path=TOKEN_PATH)
    else:
        try:  # phiên của streaming có thể sắp hết hạn → gia hạn trước khi gọi REST
            keep_fresh(auth, TOKEN_PATH)
        except Exception as exc:  # noqa: BLE001
            log.warning("Không gia hạn được phiên streaming (%s) — đăng nhập lại không OTP.", exc)
            auth = login(s)
    if symbols is None:
        symbols = resolve_universe(market_data(auth), s.symbol_tokens, s.universe_path)
    # Mã đã có lịch sử: chỉ bổ sung vài ngày gần nhất. Mã mới thêm vào rổ: kéo đủ 30 ngày nến 1 phút + 120 ngày nến ngày.
    have = storage.bar_days()
    new_syms = [x for x in symbols if have.get(x, 0) < 15]
    old_syms = [x for x in symbols if x not in new_syms]
    if old_syms:
        fetch_history(auth, storage, old_syms, intraday_days=args.intraday_days, daily_days=40,
                      token_path=TOKEN_PATH)
    if new_syms:
        log.info("Kéo lịch sử đầy đủ cho %d mã mới: %s", len(new_syms), ", ".join(new_syms))
        fetch_history(auth, storage, new_syms, intraday_days=30, daily_days=120, token_path=TOKEN_PATH)
    n = update_spread_daily(storage, symbols, load_boards(s.universe_path))
    written = storage.export_sample(ROOT / "data_sample", symbols[0])
    log.info("Xong: %d dòng spread theo ngày, mẫu: %s", n, ", ".join(p.name for p in written))
    log.info("Phiên đăng nhập: %s", token_summary(auth.token))
    storage.log_event("daily_done", f"symbols={len(symbols)} spread_rows={n}")


if __name__ == "__main__":
    main()
