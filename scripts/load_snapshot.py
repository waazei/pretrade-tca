"""Tải và nhập bộ dữ liệu đã thu (snapshot) vào storage/market.db để dùng ngay, không cần tài khoản SSI.

Chạy:
    python scripts/load_snapshot.py                    # tải bản mới nhất từ GitHub Releases
    python scripts/load_snapshot.py duong/dan/tca-vn-data.zip   # dùng file đã tải sẵn
    python scripts/load_snapshot.py --force            # thay DB đang có (DB cũ được giữ làm bản sao lưu)
"""
import argparse
import ssl
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

import _bootstrap  # noqa: F401

from data.snapshot import SnapshotError, describe, restore_snapshot
from ssi_api.config import DB_PATH, SPREAD_CAL_PATH

# Cố định bản phát hành data-v1 (không dùng "latest") để ai tải cũng nhận đúng bộ dữ liệu dùng trong báo cáo.
RELEASE_URL = "https://github.com/waazei/pretrade-tca/releases/download/data-v1/tca-vn-data.zip"


def download(url: str, dest: Path) -> None:
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "tca-vn-loader"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            done, last = 0, 0.0
            while chunk := resp.read(1024 * 1024):
                out.write(chunk)
                done += len(chunk)
                if time.time() - last > 1 or done == total:
                    last = time.time()
                    pct = f" ({done / total:5.1%})" if total else ""
                    print(f"\r    Đã tải {done / 1e6:,.0f} MB{pct}", end="", flush=True)
        print()
    except urllib.error.HTTPError as exc:
        part.unlink(missing_ok=True)
        if exc.code == 404:
            raise SystemExit("Chưa tìm thấy file dữ liệu trên GitHub Releases của dự án.")
        raise SystemExit(f"Tải thất bại: HTTP {exc.code}")
    except urllib.error.URLError as exc:
        part.unlink(missing_ok=True)
        hint = ""
        if isinstance(exc.reason, ssl.SSLError):
            hint = ("\nTrên macOS (Python cài từ python.org): mở Applications → Python 3.x → "
                    "Install Certificates.command rồi chạy lại.")
        raise SystemExit(f"Không tải được ({exc.reason}).{hint}\n"
                         f"Có thể tải thủ công tại {url} rồi chạy: python scripts/load_snapshot.py <đường dẫn file>")
    part.replace(dest)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("zip", nargs="?", help="file tca-vn-data.zip đã tải sẵn (bỏ trống để tự tải)")
    ap.add_argument("--url", default=RELEASE_URL, help="địa chỉ tải snapshot")
    ap.add_argument("--force", action="store_true", help="thay DB đang có")
    ap.add_argument("--keep", action="store_true", help="giữ lại file zip sau khi nhập")
    args = ap.parse_args()

    if DB_PATH.exists() and DB_PATH.stat().st_size > 0 and not args.force:
        sys.exit(f"{DB_PATH} đã có dữ liệu. Thêm --force để thay (DB cũ sẽ được giữ lại thành bản sao lưu).")

    downloaded = False
    if args.zip:
        zip_path = Path(args.zip).expanduser()
        if not zip_path.exists():
            sys.exit(f"Không tìm thấy {zip_path}")
    else:
        zip_path = DB_PATH.parent / "tca-vn-data.zip"
        zip_path.parent.mkdir(parents=True, exist_ok=True)
        print(f"Tải dữ liệu từ {args.url}")
        download(args.url, zip_path)
        downloaded = True

    try:
        manifest = restore_snapshot(zip_path, DB_PATH, calibration_path=SPREAD_CAL_PATH, force=args.force)
    except SnapshotError as exc:
        sys.exit(f"Lỗi: {exc}")
    if downloaded and not args.keep:
        zip_path.unlink(missing_ok=True)

    print("\nĐã nhập dữ liệu vào storage/market.db:")
    for line in describe(manifest):
        print("  " + line)
    print("\nMở giao diện: streamlit run src/app/streamlit_app.py")


if __name__ == "__main__":
    main()
