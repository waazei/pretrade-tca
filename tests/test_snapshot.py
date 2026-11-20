"""Snapshot phải là bản sao nguyên vẹn: nhập lại ra đúng từng dòng; file hỏng hay lệch đều bị từ chối."""
import json
import sqlite3
import zipfile

import pytest

from data.snapshot import SnapshotError, build_snapshot, read_manifest, restore_snapshot, table_stats
from data.storage import Storage


@pytest.fixture
def source_db(tmp_path):
    db = tmp_path / "src" / "market.db"
    st = Storage(db)
    with st.connect() as con:
        for d, n in (("2026-11-18", 3), ("2026-11-19", 2)):
            for i in range(n):
                con.execute("INSERT INTO trades (symbol, ts, trading_date, last_price, last_vol, msg_hash, received_at)"
                            " VALUES (?,?,?,?,?,?,?)", ("AAA", f"{d}T09:0{i}:00+07:00", d, 10.0 + i, 100, f"{d}-{i}",
                                                       f"{d}T09:0{i}:01+07:00"))
        con.execute("INSERT INTO collector_log (ts, event, detail) VALUES ('2026-11-19T15:05:00', 'stop', 'x')")
    return db


def _dump(db, table):
    con = sqlite3.connect(db)
    try:
        return con.execute(f"SELECT * FROM {table} ORDER BY 1").fetchall()
    finally:
        con.close()


def test_roundtrip_keeps_every_row(source_db, tmp_path):
    cal = tmp_path / "src" / "spread_calibration.json"
    cal.write_text('{"factor": 1.2}', encoding="utf-8")
    out = tmp_path / "dist" / "tca-vn-data.zip"
    manifest = build_snapshot(source_db, out, calibration_path=cal, log=lambda m: None)
    assert manifest["tables"]["trades"]["by_date"] == {"2026-11-18": 3, "2026-11-19": 2}
    with zipfile.ZipFile(out) as zf:
        assert set(zf.namelist()) == {"market.db", "manifest.json", "spread_calibration.json"}

    target = tmp_path / "user" / "market.db"
    target_cal = tmp_path / "user" / "spread_calibration.json"
    restore_snapshot(out, target, calibration_path=target_cal, log=lambda m: None)
    for table in ("trades", "collector_log"):
        assert _dump(target, table) == _dump(source_db, table)
    assert table_stats(target) == table_stats(source_db)
    assert json.loads(target_cal.read_text(encoding="utf-8")) == {"factor": 1.2}


def test_refuses_to_overwrite_without_force_and_keeps_backup(source_db, tmp_path):
    out = tmp_path / "snap.zip"
    build_snapshot(source_db, out, log=lambda m: None)
    target = tmp_path / "user" / "market.db"
    Storage(target)  # DB đã có sẵn
    with pytest.raises(SnapshotError):
        restore_snapshot(out, target, log=lambda m: None)
    restore_snapshot(out, target, force=True, log=lambda m: None)
    assert len(list(target.parent.glob("market.backup-*.db"))) == 1
    assert table_stats(target)["trades"]["rows"] == 5


def test_rejects_corrupted_snapshot(source_db, tmp_path):
    out = tmp_path / "snap.zip"
    build_snapshot(source_db, out, log=lambda m: None)
    manifest = read_manifest(out)
    manifest["tables"]["trades"]["rows"] = 999          # manifest không khớp dữ liệu
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(out) as src, zipfile.ZipFile(bad, "w") as dst:
        dst.writestr("market.db", src.read("market.db"))
        dst.writestr("manifest.json", json.dumps(manifest))
    target = tmp_path / "user" / "market.db"
    with pytest.raises(SnapshotError):
        restore_snapshot(bad, target, log=lambda m: None)
    assert not target.exists()

    manifest = read_manifest(out)
    manifest["db_sha256"] = "0" * 64                     # nội dung DB bị hỏng khi tải
    with zipfile.ZipFile(out) as src, zipfile.ZipFile(bad, "w") as dst:
        dst.writestr("market.db", src.read("market.db"))
        dst.writestr("manifest.json", json.dumps(manifest))
    with pytest.raises(SnapshotError):
        restore_snapshot(bad, target, log=lambda m: None)
    assert not target.exists()

    (tmp_path / "junk.zip").write_bytes(b"not a zip")
    with pytest.raises(SnapshotError):
        restore_snapshot(tmp_path / "junk.zip", target, log=lambda m: None)
