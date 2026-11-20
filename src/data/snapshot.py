"""Đóng gói và khôi phục bản sao dữ liệu (snapshot) của storage/market.db.

Snapshot là bản sao NGUYÊN VẸN của cơ sở dữ liệu: không lọc, không tính lại, không sửa dòng nào.
Bản sao được tạo bằng `VACUUM INTO` của SQLite (chỉ dồn trang trống, nội dung giữ nguyên), rồi nén
thành một file zip kèm `manifest.json`: số dòng từng bảng theo từng phiên và mã SHA-256 của file DB.
Khi nhập, mọi con số này được kiểm tra lại trước khi DB được đưa vào chỗ.

Không bao giờ đóng gói `.env` hay `storage/token.json`.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

FORMAT_VERSION = 1
DB_MEMBER = "market.db"
MANIFEST_MEMBER = "manifest.json"
CALIBRATION_MEMBER = "spread_calibration.json"
_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
_CHUNK = 4 * 1024 * 1024


class SnapshotError(RuntimeError):
    """Snapshot hỏng, không khớp manifest, hoặc thao tác không an toàn."""


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def table_stats(db_path: str | Path) -> dict:
    """Số dòng của mọi bảng; bảng có cột trading_date thì đếm thêm theo từng phiên."""
    if not Path(db_path).exists():
        raise SnapshotError(f"Không tìm thấy {db_path}")
    con = sqlite3.connect(db_path, timeout=60)
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        out = {}
        for t in tables:
            cols = {r[1] for r in con.execute(f'PRAGMA table_info("{t}")')}
            entry = {"rows": con.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]}
            if "trading_date" in cols:
                entry["by_date"] = {d: n for d, n in con.execute(
                    f'SELECT trading_date, COUNT(*) FROM "{t}" GROUP BY trading_date ORDER BY trading_date')}
            if "symbol" in cols:
                entry["symbols"] = con.execute(f'SELECT COUNT(DISTINCT symbol) FROM "{t}"').fetchone()[0]
            out[t] = entry
        return out
    finally:
        con.close()


def _diff(expected: dict, actual: dict) -> list[str]:
    problems = []
    for t, e in expected.items():
        a = actual.get(t)
        if a is None:
            problems.append(f"thiếu bảng {t}")
        elif a != e:
            problems.append(f"bảng {t}: {e.get('rows')} dòng mong đợi, có {a.get('rows')}")
    return problems


def build_snapshot(db_path: str | Path, out_zip: str | Path, calibration_path: str | Path | None = None,
                   log: Callable[[str], None] = print) -> dict:
    """Tạo snapshot từ db_path, ghi ra out_zip. Trả về manifest."""
    db_path, out_zip = Path(db_path), Path(out_zip)
    if not db_path.exists():
        raise SnapshotError(f"Không tìm thấy {db_path}")
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = out_zip.with_name(out_zip.stem + ".tmp.db")
    tmp_zip = out_zip.with_name(out_zip.name + ".part")
    for p in (tmp_db, tmp_zip):
        p.unlink(missing_ok=True)
    try:
        log("1/4 Sao chép cơ sở dữ liệu (VACUUM INTO)…")
        con = sqlite3.connect(db_path, timeout=60)
        try:
            con.execute("VACUUM INTO ?", (str(tmp_db),))
        finally:
            con.close()

        log("2/4 Kiểm tra bản sao…")
        check = sqlite3.connect(tmp_db)
        try:
            ok = check.execute("PRAGMA quick_check").fetchone()[0]
            check.execute("PRAGMA journal_mode=DELETE")  # bản sao là một file độc lập, không kèm -wal
        finally:
            check.close()
        if ok != "ok":
            raise SnapshotError(f"Bản sao không toàn vẹn: {ok}")
        source, copy = table_stats(db_path), table_stats(tmp_db)
        problems = _diff(copy, source)
        if problems:
            raise SnapshotError("Bản sao lệch với DB gốc (có thể bộ thu đang ghi — chạy lại sau 15:05): "
                                + "; ".join(problems))

        manifest = {
            "format": FORMAT_VERSION,
            "created_at": datetime.now(_TZ).isoformat(timespec="seconds"),
            "db_file": DB_MEMBER,
            "db_bytes": tmp_db.stat().st_size,
            "db_sha256": sha256_file(tmp_db),
            "tables": copy,
            "files": [DB_MEMBER],
        }
        cal = Path(calibration_path) if calibration_path else None
        if cal is not None and cal.exists():
            manifest["files"].append(CALIBRATION_MEMBER)

        log("3/4 Nén…")
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6,
                             allowZip64=True) as zf:
            zf.write(tmp_db, DB_MEMBER)
            if CALIBRATION_MEMBER in manifest["files"]:
                zf.write(cal, CALIBRATION_MEMBER)
            zf.writestr(MANIFEST_MEMBER, json.dumps(manifest, ensure_ascii=False, indent=2))
        os.replace(tmp_zip, out_zip)
        log("4/4 Xong.")
        return manifest
    finally:
        for p in (tmp_db, tmp_zip):
            p.unlink(missing_ok=True)


def read_manifest(zip_path: str | Path) -> dict:
    try:
        with zipfile.ZipFile(zip_path) as zf:
            manifest = json.loads(zf.read(MANIFEST_MEMBER).decode("utf-8"))
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as exc:
        raise SnapshotError(f"{zip_path} không phải snapshot hợp lệ ({exc})") from exc
    if manifest.get("format") != FORMAT_VERSION:
        raise SnapshotError(f"Phiên bản snapshot không hỗ trợ: {manifest.get('format')}")
    return manifest


def restore_snapshot(zip_path: str | Path, db_path: str | Path, calibration_path: str | Path | None = None,
                     force: bool = False, log: Callable[[str], None] = print) -> dict:
    """Giải nén và kiểm chứng snapshot rồi đặt vào db_path. Trả về manifest.

    DB đang có sẵn chỉ bị thay khi force=True; khi đó DB cũ được đổi tên thành bản sao lưu.
    """
    zip_path, db_path = Path(zip_path), Path(db_path)
    if db_path.exists() and db_path.stat().st_size > 0 and not force:
        raise SnapshotError(f"{db_path} đã có dữ liệu. Thêm --force để thay (DB cũ sẽ được giữ lại thành bản sao lưu).")
    manifest = read_manifest(zip_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = db_path.with_name(db_path.name + ".restore")
    tmp_db.unlink(missing_ok=True)
    try:
        log("1/3 Giải nén…")
        h = hashlib.sha256()
        with zipfile.ZipFile(zip_path) as zf, zf.open(manifest["db_file"]) as src, open(tmp_db, "wb") as dst:
            for chunk in iter(lambda: src.read(_CHUNK), b""):
                h.update(chunk)
                dst.write(chunk)
        log("2/3 Kiểm chứng (SHA-256 và số dòng từng phiên)…")
        if h.hexdigest() != manifest["db_sha256"]:
            raise SnapshotError("Mã SHA-256 không khớp manifest — file tải về bị hỏng, hãy tải lại.")
        problems = _diff(manifest["tables"], table_stats(tmp_db))
        if problems:
            raise SnapshotError("Số dòng không khớp manifest: " + "; ".join(problems))

        log("3/3 Đặt dữ liệu vào chỗ…")
        if db_path.exists():
            stamp = datetime.now(_TZ).strftime("%Y%m%d-%H%M%S")
            backup = db_path.with_name(f"{db_path.stem}.backup-{stamp}{db_path.suffix}")
            os.replace(db_path, backup)
            log(f"    DB cũ được giữ lại tại {backup.name}")
        for suffix in ("-wal", "-shm"):
            Path(str(db_path) + suffix).unlink(missing_ok=True)
        os.replace(tmp_db, db_path)
        if calibration_path is not None and CALIBRATION_MEMBER in manifest.get("files", []):
            with zipfile.ZipFile(zip_path) as zf, zf.open(CALIBRATION_MEMBER) as src, \
                    open(calibration_path, "wb") as dst:
                shutil.copyfileobj(src, dst)
        return manifest
    finally:
        tmp_db.unlink(missing_ok=True)


def describe(manifest: dict) -> list[str]:
    """Vài dòng tóm tắt nội dung snapshot để in ra màn hình."""
    t = manifest["tables"]
    lines = [f"Tạo lúc {manifest['created_at']}, DB {manifest['db_bytes'] / 1e9:.2f} GB"]
    for name, label in (("quotes", "Sổ lệnh"), ("trades", "Khớp lệnh"), ("bars_1m", "Nến 1 phút"),
                        ("daily", "Nến ngày")):
        if name in t:
            dates = sorted(t[name].get("by_date", {}))
            span = f"{len(dates)} phiên, {dates[0]} → {dates[-1]}" if dates else "trống"
            lines.append(f"{label:<11}: {t[name]['rows']:>12,} dòng · {t[name].get('symbols', 0)} mã · {span}")
    return lines
