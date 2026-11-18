"""Kiểm tra .env + đăng nhập SSI v3 + lấy thử nến của 1 mã. Không in key ra màn hình.

Chạy: python scripts/check_connection.py
"""
from datetime import date, timedelta

import _bootstrap  # noqa: F401

from data.cleaning import normalize_bar
from ssi_api.client import fetch_ohlc, login, market_data, resolve_universe, token_summary
from ssi_api.config import TOKEN_PATH, get_settings


def main() -> None:
    s = get_settings()
    print(f"SYMBOLS   : {','.join(s.symbol_tokens)}")
    print(f"API key   : {'có' if s.has_credentials else 'THIẾU — điền SSI_API_KEY / SSI_API_SECRET trong .env'}")
    if not s.has_credentials:
        return
    auth = login(s, token_path=TOKEN_PATH)
    print(f"Đăng nhập : OK — {token_summary(auth.token)}")
    symbols = resolve_universe(market_data(auth), s.symbol_tokens, s.universe_path)
    print(f"Rổ mã     : {len(symbols)} mã → {', '.join(symbols)}")
    print(f"            (đã chốt vào {s.universe_path.name}; xem mã bị bỏ trong file đó)")
    sym, today = symbols[0], date.today()
    for tf, days in (("1d", 10), ("1m", 3)):
        rows = fetch_ohlc(auth, sym, tf, today - timedelta(days=days), today)
        bars = [b for b in (normalize_bar(r) for r in rows) if b]
        print(f"\n{sym} nến {tf}: {len(rows)} dòng nhận, {len(bars)} dòng hợp lệ")
        if rows:
            print("  dòng thô cuối  :", rows[-1])
        if bars:
            print("  sau chuẩn hóa  :", bars[-1])


if __name__ == "__main__":
    main()
