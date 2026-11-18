import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def _session_minutes():
    m = [(9, x) for x in range(60)] + [(10, x) for x in range(60)] + [(11, x) for x in range(30)]
    m += [(13, x) for x in range(60)] + [(14, x) for x in range(45)]
    return m


@pytest.fixture
def bars_3days() -> pd.DataFrame:
    """Nến 1 phút 3 ngày, giá đi ngang quanh 100.000, khối lượng chữ U."""
    rows = []
    mins = _session_minutes()
    n = len(mins)
    x = np.linspace(-1, 1, n)
    w = 0.3 + x ** 4
    for d in range(3):
        day = datetime(2026, 11, 10 + d, tzinfo=TZ)
        for i, (hh, mm) in enumerate(mins):
            ts = day.replace(hour=hh, minute=mm)
            px = 100_000 + (i % 7 - 3) * 100
            rows.append({"symbol": "TST", "ts": ts, "trading_date": ts.strftime("%Y-%m-%d"),
                         "open": px, "high": px + 100, "low": px - 100, "close": px + (100 if i % 2 else -100),
                         "volume": float(int(w[i] * 1000) * 100), "value": None})
    return pd.DataFrame(rows)


@pytest.fixture
def quote_row() -> dict:
    return {"bid_px1": 99_900, "bid_vol1": 1_000, "bid_px2": 99_800, "bid_vol2": 2_000, "bid_px3": 99_700, "bid_vol3": 3_000,
            "ask_px1": 100_100, "ask_vol1": 1_000, "ask_px2": 100_200, "ask_vol2": 2_000, "ask_px3": 100_300, "ask_vol3": 3_000}
