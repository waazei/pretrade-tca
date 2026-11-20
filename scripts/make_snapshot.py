"""Đóng gói storage/market.db thành dist/tca-vn-data.zip để đăng lên GitHub Releases.

Bản sao giữ nguyên toàn bộ dữ liệu (không lọc, không sửa). Không chứa .env hay token.json.
Chạy khi bộ thu KHÔNG hoạt động (sau 15:05 hoặc ngày nghỉ).

Chạy:  python scripts/make_snapshot.py [--out dist/tca-vn-data.zip]
"""
import argparse
import time
from pathlib import Path

import _bootstrap  # noqa: F401
from _bootstrap import ROOT

from data.snapshot import SnapshotError, build_snapshot, describe, sha256_file
from ssi_api.config import DB_PATH, SPREAD_CAL_PATH

ASSET_NAME = "tca-vn-data.zip"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "dist" / ASSET_NAME), help="đường dẫn file zip đầu ra")
    args = ap.parse_args()

    t0 = time.time()
    try:
        manifest = build_snapshot(DB_PATH, args.out, calibration_path=SPREAD_CAL_PATH)
    except SnapshotError as exc:
        raise SystemExit(f"Lỗi: {exc}")
    out = Path(args.out)
    print()
    for line in describe(manifest):
        print("  " + line)
    print(f"\nĐã tạo {out} ({out.stat().st_size / 1e6:,.0f} MB) trong {time.time() - t0:,.0f} giây.")
    print(f"SHA-256 file zip: {sha256_file(out)}")
    print("\nBước tiếp theo: GitHub → Releases → Draft a new release → kéo thả file này vào mục Assets.")
    print(f"Giữ nguyên tên file '{ASSET_NAME}' để lệnh load_snapshot.py tải được tự động.")


if __name__ == "__main__":
    main()
