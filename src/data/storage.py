"""Lưu trữ SQLite — một file duy nhất, chế độ WAL để collector ghi trong khi app đọc."""
from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterable

import pandas as pd

from ssi_api.security import redact

from .cleaning import clean_frame, now_vn
from .schema import DEPTH_LEVELS, SCHEMA_SQL

log = logging.getLogger(__name__)

QUOTE_COLS = (
    ["symbol", "ts", "trading_date"]
    + [f"{p}{i}" for i in range(1, DEPTH_LEVELS + 1) for p in ("bid_px", "bid_vol", "ask_px", "ask_vol")]
    + ["msg_hash", "received_at"]
)
TRADE_COLS = ["symbol", "ts", "trading_date", "last_price", "last_vol", "total_vol",
              "avg_price", "side", "msg_hash", "received_at"]
BAR_COLS = ["symbol", "ts", "trading_date", "open", "high", "low", "close", "volume", "value"]
DAILY_COLS = ["symbol", "trading_date", "open", "high", "low", "close", "volume", "value"]
SPREAD_COLS = ["symbol", "trading_date", "source", "spread_bps", "n_obs", "tick_bps", "ar_bps", "cs_bps"]
COLLECTOR_EVENTS = ("start", "heartbeat", "connection", "data_gap", "stream_failed", "stream_error",
                    "db_error", "db_recovered", "stop", "stop_timeout")


class Storage:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as con:
            con.executescript(SCHEMA_SQL)
            con.execute("PRAGMA journal_mode=WAL;")
            cols = {r[1] for r in con.execute("PRAGMA table_info(daily)")}
            if "vwap" not in cols:  # DB tạo bởi phiên bản trước
                con.execute("ALTER TABLE daily ADD COLUMN vwap REAL")

    @contextmanager
    def connect(self):
        con = sqlite3.connect(self.db_path, timeout=30, check_same_thread=False)
        try:
            yield con
            con.commit()
        finally:
            con.close()

    # ------------------------------------------------------------ ghi
    def _insert_many(self, table: str, cols: list[str], rows: Iterable[dict], ignore=True) -> int:
        rows = list(rows)
        if not rows:
            return 0
        verb = "INSERT OR IGNORE" if ignore else "INSERT OR REPLACE"
        sql = f"{verb} INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})"
        with self.connect() as con:
            cur = con.executemany(sql, [[r.get(c) for c in cols] for r in rows])
            return cur.rowcount if cur.rowcount is not None else 0

    def insert_quotes(self, rows: Iterable[dict]) -> int:
        return self._insert_many("quotes", QUOTE_COLS, rows)

    def insert_trades(self, rows: Iterable[dict]) -> int:
        return self._insert_many("trades", TRADE_COLS, rows)

    def upsert_bars(self, rows: Iterable[dict]) -> int:
        return self._insert_many("bars_1m", BAR_COLS, rows, ignore=False)

    def upsert_daily(self, rows: Iterable[dict]) -> int:
        """Ghi OHLC ngày; giữ nguyên cột vwap đã có (không bị REPLACE xóa)."""
        rows = list(rows)
        if not rows:
            return 0
        cols = ",".join(DAILY_COLS)
        upd = ",".join(f"{c}=excluded.{c}" for c in DAILY_COLS[2:])
        sql = (f"INSERT INTO daily ({cols}) VALUES ({','.join('?' * len(DAILY_COLS))}) "
               f"ON CONFLICT(symbol, trading_date) DO UPDATE SET {upd}")
        with self.connect() as con:
            con.executemany(sql, [[r.get(c) for c in DAILY_COLS] for r in rows])
        return len(rows)

    def set_daily_vwap(self, rows: Iterable[dict]) -> int:
        """rows: [{symbol, trading_date, vwap}] — VWAP chính thức từ securitiesSummary."""
        rows = [r for r in rows if r.get("vwap")]
        with self.connect() as con:
            con.executemany("UPDATE daily SET vwap=? WHERE symbol=? AND trading_date=?",
                            [(r["vwap"], r["symbol"], r["trading_date"]) for r in rows])
        return len(rows)

    def upsert_spread_daily(self, rows: Iterable[dict]) -> int:
        return self._insert_many("spread_daily", SPREAD_COLS, rows, ignore=False)

    def load_spread_daily(self, symbol: str | None = None, source: str | None = None) -> pd.DataFrame:
        sql, params = "SELECT * FROM spread_daily WHERE 1=1", []
        if symbol:
            sql += " AND symbol=?"; params.append(symbol.upper())
        if source:
            sql += " AND source=?"; params.append(source)
        return self._read(sql + " ORDER BY symbol, trading_date", tuple(params))

    def quote_dates(self) -> pd.DataFrame:
        """[symbol, trading_date, n] — các ngày đã có sổ lệnh thật."""
        return self._read("SELECT symbol, trading_date, COUNT(*) AS n FROM quotes GROUP BY 1, 2")

    def log_event(self, event: str, detail: str = "") -> None:
        with self.connect() as con:
            con.execute("INSERT INTO collector_log (ts, event, detail) VALUES (?,?,?)",
                        (now_vn().isoformat(), event, redact(detail)[:2000]))   # không lưu khóa/token vào DB

    # ------------------------------------------------------------ đọc
    def _read(self, sql: str, params: tuple = ()) -> pd.DataFrame:
        with self.connect() as con:
            return pd.read_sql_query(sql, con, params=params)

    def load_quotes(self, symbol: str, start: str | None = None, end: str | None = None) -> pd.DataFrame:
        sql, params = "SELECT * FROM quotes WHERE symbol=?", [symbol.upper()]
        if start:
            sql += " AND trading_date>=?"; params.append(start)
        if end:
            sql += " AND trading_date<=?"; params.append(end)
        return clean_frame(self._read(sql + " ORDER BY ts", tuple(params)))

    def load_trades(self, symbol: str, start: str | None = None, end: str | None = None) -> pd.DataFrame:
        sql, params = "SELECT * FROM trades WHERE symbol=?", [symbol.upper()]
        if start:
            sql += " AND trading_date>=?"; params.append(start)
        if end:
            sql += " AND trading_date<=?"; params.append(end)
        return clean_frame(self._read(sql + " ORDER BY ts", tuple(params)))

    def load_bars(self, symbol: str, start: str | None = None, end: str | None = None) -> pd.DataFrame:
        sql, params = "SELECT * FROM bars_1m WHERE symbol=?", [symbol.upper()]
        if start:
            sql += " AND trading_date>=?"; params.append(start)
        if end:
            sql += " AND trading_date<=?"; params.append(end)
        return clean_frame(self._read(sql + " ORDER BY ts", tuple(params)))

    def load_daily(self, symbol: str, lookback_days: int | None = None) -> pd.DataFrame:
        df = self._read("SELECT * FROM daily WHERE symbol=? ORDER BY trading_date", (symbol.upper(),))
        if lookback_days and len(df) > lookback_days:
            df = df.tail(lookback_days)
        return df.reset_index(drop=True)

    def last_date(self, table: str, symbol: str) -> str | None:
        """Ngày giao dịch gần nhất có dữ liệu của một mã trong bảng quotes/trades/bars_1m."""
        assert table in ("quotes", "trades", "bars_1m")
        r = self._read(f"SELECT MAX(trading_date) AS d FROM {table} WHERE symbol=?", (symbol.upper(),))
        return r["d"].iloc[0] if not r.empty else None

    def bar_days(self) -> dict[str, int]:
        """Số phiên nến 1 phút đã có của từng mã."""
        r = self._read("SELECT symbol, COUNT(DISTINCT trading_date) AS n FROM bars_1m GROUP BY symbol")
        return dict(zip(r["symbol"], r["n"])) if not r.empty else {}

    def load_latest_quote(self, symbol: str) -> pd.DataFrame:
        """Chỉ dòng quote mới nhất (dùng cho walk-the-book), tránh nạp cả lịch sử sổ lệnh."""
        df = self._read("SELECT * FROM quotes WHERE symbol=? ORDER BY ts DESC LIMIT 1", (symbol.upper(),))
        return clean_frame(df)

    def load_quote_at(self, symbol: str, before_iso: str) -> pd.DataFrame:
        """Dòng quote cuối cùng TRƯỚC thời điểm `before_iso` (ISO, giờ VN) — dùng khi phát lại một phiên đã lưu."""
        df = self._read("SELECT * FROM quotes WHERE symbol=? AND ts<? ORDER BY ts DESC LIMIT 1",
                        (symbol.upper(), before_iso))
        return clean_frame(df)

    def symbols(self) -> list[str]:
        q = self._read("SELECT DISTINCT symbol FROM trades UNION SELECT DISTINCT symbol FROM bars_1m "
                       "UNION SELECT DISTINCT symbol FROM daily ORDER BY 1")
        return q["symbol"].tolist() if not q.empty else []

    def trading_dates(self, symbol: str | None = None) -> list[str]:
        if symbol:
            q = self._read("SELECT DISTINCT trading_date FROM trades WHERE symbol=? ORDER BY 1", (symbol.upper(),))
        else:
            q = self._read("SELECT DISTINCT trading_date FROM trades ORDER BY 1")
        return q["trading_date"].tolist() if not q.empty else []

    def status(self) -> dict:
        """Thông tin trạng thái dữ liệu cho giao diện: cập nhật gần nhất, số bản ghi, log."""
        out: dict = {}
        for t in ("quotes", "trades", "bars_1m", "daily"):
            r = self._read(f"SELECT COUNT(*) AS n, MAX(ts) AS last_ts FROM {t}"
                           if t != "daily" else "SELECT COUNT(*) AS n, MAX(trading_date) AS last_ts FROM daily")
            out[t] = {"rows": int(r["n"].iloc[0]), "last_ts": r["last_ts"].iloc[0]}
        # Chỉ sự kiện của bộ thu realtime: nhật ký kéo lịch sử (history_*, daily_done…) không được đẩy chúng
        # ra khỏi cửa sổ đọc, nếu không giao diện sẽ hiểu nhầm trạng thái bộ thu.
        marks = ",".join("?" * len(COLLECTOR_EVENTS))
        out["log"] = self._read(f"SELECT ts, event, detail FROM collector_log WHERE event IN ({marks}) "
                                "ORDER BY id DESC LIMIT 50", COLLECTOR_EVENTS)
        return out

    # ------------------------------------------------------------ xuất mẫu
    def export_sample(self, out_dir: str | Path, symbol: str, rows: int = 200) -> list[Path]:
        """Ghi vài trăm dòng dữ liệu THẬT gần nhất của một mã ra CSV (thư mục data_sample/)."""
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        written = []
        for table, order in (("quotes", "ts"), ("trades", "ts"), ("bars_1m", "ts"), ("daily", "trading_date")):
            df = self._read(f"SELECT * FROM {table} WHERE symbol=? ORDER BY {order} DESC LIMIT ?",
                            (symbol.upper(), rows))
            if df.empty:
                continue
            path = out_dir / f"{table}_{symbol.upper()}.csv"
            df.drop(columns=[c for c in ("id", "msg_hash") if c in df.columns]).iloc[::-1].to_csv(path, index=False)
            written.append(path)
        return written
