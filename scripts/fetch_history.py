"""Kéo nến 1 phút + nến ngày cho rổ mã trong .env, rồi xuất mẫu dữ liệu thật ra data_sample/.

Chạy mỗi chiều sau 15:00:  python scripts/fetch_history.py [--intraday-days 30] [--daily-days 120] [--only-missing]
Rổ mã lấy từ data_sample/universe.json (chốt lần đầu); --refresh-universe để lấy lại theo SYMBOLS.
Dùng lại phiên đăng nhập đã lưu (storage/token.json) nên không làm rớt phiên của run_daily.py đang chạy.
"""
import argparse

import _bootstrap  # noqa: F401
from _bootstrap import ROOT

from analytics.spread_model import load_boards, update_spread_daily
from data.historical import fetch_history
from data.storage import Storage
from ssi_api.client import login, market_data, resolve_universe
from ssi_api.config import TOKEN_PATH, get_settings


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--intraday-days", type=int, default=30)
    ap.add_argument("--daily-days", type=int, default=120)
    ap.add_argument("--refresh-universe", action="store_true", help="lấy lại thành phần rổ từ SSI")
    ap.add_argument("--only-missing", action="store_true",
                    help="chỉ kéo các mã chưa đủ 15 ngày nến 1 phút (vd. mã bị lỗi lần trước)")
    args = ap.parse_args()

    s = get_settings()
    storage = Storage(s.db_path)
    auth = login(s, token_path=TOKEN_PATH)
    symbols = resolve_universe(market_data(auth), s.symbol_tokens, s.universe_path, args.refresh_universe)
    targets = symbols
    if args.only_missing:
        have = storage.bar_days()
        targets = [x for x in symbols if have.get(x, 0) < 15]
        print(f"Thiếu lịch sử: {len(targets)} mã — {', '.join(targets) or '(không có)'}")
    print(f"Kéo {len(targets)}/{len(symbols)} mã — ước tính vài phút (giới hạn 4 yêu cầu/giây)…")
    summary = fetch_history(auth, storage, targets, args.intraday_days, args.daily_days, token_path=TOKEN_PATH)
    for sym, r in summary.items():
        print(f"{sym:>6}: nến 1m={r['bars']:>6} (từ {r['first_bar']})  nến ngày={r['daily']:>4}"
              f"  VWAP={r['vwap']:>3}{'  LỖI: ' + r['error'] if r['error'] else ''}")
    n = update_spread_daily(storage, symbols, load_boards(s.universe_path))
    print(f"Đã tính {n} dòng spread theo ngày (ước lượng từ nến; spread thật nếu đã có sổ lệnh).")
    written = storage.export_sample(ROOT / "data_sample", symbols[0])
    print("Đã xuất mẫu:", ", ".join(p.name for p in written))


if __name__ == "__main__":
    main()
