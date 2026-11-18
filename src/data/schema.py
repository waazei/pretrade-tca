"""Lược đồ SQLite. Mọi `ts` là chuỗi ISO-8601 có múi giờ (+07:00)."""

DEPTH_LEVELS = 10  # HNX/UPCOM tối đa 10 mức; HOSE chỉ 3 (các mức còn lại NULL)

_quote_cols = ",\n".join(
    f"    bid_px{i} REAL, bid_vol{i} REAL, ask_px{i} REAL, ask_vol{i} REAL"
    for i in range(1, DEPTH_LEVELS + 1)
)

SCHEMA_SQL = f"""
CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    ts TEXT NOT NULL,
    trading_date TEXT NOT NULL,
{_quote_cols},
    msg_hash TEXT NOT NULL UNIQUE,
    received_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_quotes_symbol_ts ON quotes(symbol, ts);

CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    ts TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    last_price REAL,
    last_vol REAL,
    total_vol REAL,
    avg_price REAL,
    side TEXT,
    msg_hash TEXT NOT NULL UNIQUE,
    received_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_trades_symbol_ts ON trades(symbol, ts);

CREATE TABLE IF NOT EXISTS bars_1m (
    symbol TEXT NOT NULL,
    ts TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL,
    volume REAL, value REAL,
    PRIMARY KEY (symbol, ts)
);

CREATE TABLE IF NOT EXISTS daily (
    symbol TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    open REAL, high REAL, low REAL, close REAL,
    volume REAL, value REAL,
    vwap REAL,                         -- giá bình quân chính thức (securitiesSummary.average_price)
    PRIMARY KEY (symbol, trading_date)
);

-- Spread theo ngày: 'quote' = đo từ sổ lệnh thật (X-QUOTE); 'est' = ước lượng từ nến 1 phút
CREATE TABLE IF NOT EXISTS spread_daily (
    symbol TEXT NOT NULL,
    trading_date TEXT NOT NULL,
    source TEXT NOT NULL,
    spread_bps REAL,
    n_obs INTEGER,
    tick_bps REAL, ar_bps REAL, cs_bps REAL,
    PRIMARY KEY (symbol, trading_date, source)
);

CREATE TABLE IF NOT EXISTS collector_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    event TEXT NOT NULL,
    detail TEXT
);
"""
