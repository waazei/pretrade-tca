"""Kiểm tra: luồng WebSocket sổ lệnh của SSI có nhận phiên đăng nhập KHÔNG có OTP hay không.

Chạy:  python scripts/check_stream_no_otp.py [--symbol TCB] [--seconds 30]
- Đăng nhập bằng API key/secret trong .env, KHÔNG dùng OTP và KHÔNG dùng lại token.json (không ảnh hưởng phiên đã lưu).
- Mở WebSocket, đăng ký sổ lệnh + khớp lệnh của một mã, đếm số tin nhận được trong vài chục giây.
- Không in API key hay token. Không chạy khi bộ thu run_daily đang chạy (SSI chỉ cho 1 phiên mỗi API key).
Ngoài giờ giao dịch máy chủ không gửi tin, nên chỉ kiểm tra được bước kết nối; muốn chắc chắn hãy chạy trong phiên.
"""
import argparse
import time

import _bootstrap  # noqa: F401

from ssi_api.client import _sdk, login, message_kind, to_plain
from ssi_api.config import get_settings


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="TCB")
    ap.add_argument("--seconds", type=int, default=30)
    args = ap.parse_args()

    auth = login(get_settings(), with_otp=False, token_path=None)
    print("1. Đăng nhập KHÔNG OTP: thành công.")

    svc = _sdk().Stream(auth).streaming
    counts = {"quote": 0, "trade": 0, "other": 0}
    events = []
    svc.on_data = lambda msg: counts.__setitem__(message_kind(msg), counts.get(message_kind(msg), 0) + 1)
    try:
        svc.on_connection = lambda ev: events.append(str(to_plain(ev)))
    except AttributeError:
        pass
    try:
        svc.connect()
    except Exception as exc:  # noqa: BLE001
        print(f"2. Mở WebSocket: BỊ TỪ CHỐI ({type(exc).__name__}: {exc}).")
        print("=> Luồng sổ lệnh CẦN OTP. Không thể tự cập nhật sổ lệnh mà không duyệt OTP.")
        return
    print("2. Mở WebSocket bằng phiên không OTP: máy chủ CHẤP NHẬN kết nối.")
    svc.subscribe_symbol_quote([args.symbol])
    svc.subscribe_symbol_trade([args.symbol])
    print(f"3. Đã đăng ký sổ lệnh + khớp lệnh {args.symbol}, chờ {args.seconds} giây…")
    time.sleep(args.seconds)
    svc.disconnect()
    print(f"   Nhận được: {counts['quote']} tin sổ lệnh, {counts['trade']} tin khớp lệnh.")
    for e in events[-5:]:
        print("   Sự kiện kết nối:", e)
    if counts["quote"] > 0:
        print("=> Sổ lệnh realtime nhận được KHÔNG cần OTP.")
    else:
        print("=> Kết nối được nhưng chưa có tin nào. Nếu đang ngoài giờ giao dịch thì bình thường; "
              "hãy chạy lại trong phiên (9:15–11:30 hoặc 13:00–14:30) để kết luận.")


if __name__ == "__main__":
    main()
