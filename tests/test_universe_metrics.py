import json
from dataclasses import dataclass

import pytest

from analytics.metrics import compute_symbol_metrics, latest_book_cost
from data.cleaning import normalize_quote, normalize_trade
from data.storage import Storage
from ssi_api.client import is_stock_symbol, resolve_universe, split_tokens


@dataclass
class Info:
    symbol: str
    board: str = "HOSE"


class FakeMarketData:
    """Giả lập market_data của SDK: VN30 gồm 3 cổ phiếu + 1 chứng quyền; chỉ FPT, PVS tồn tại."""

    def __init__(self):
        self.calls = 0

    def get_securities_info_by_index(self, index):
        self.calls += 1
        return [Info("FPT"), Info("HPG"), Info("SSI"), Info("CFPT2401")] if index == "VN30" else []

    def get_securities_info(self, symbol):
        self.calls += 1
        return Info(symbol, "HNX") if symbol in ("FPT", "PVS") else None


def test_split_tokens_and_stock_symbol():
    assert split_tokens(["VN30", "fpt", "PVS", "FPT", "HNX30", ""]) == (["VN30", "HNX30"], ["FPT", "PVS"])
    assert is_stock_symbol("FPT") and not is_stock_symbol("CFPT2401") and not is_stock_symbol("E1V")


def test_resolve_universe_expands_validates_and_caches(tmp_path):
    md, cache = FakeMarketData(), tmp_path / "universe.json"
    tokens = ["VN30", "FPT", "PVS", "XYZ"]
    syms = resolve_universe(md, tokens, cache)
    assert syms == ["FPT", "HPG", "SSI", "PVS"]          # chứng quyền bị loại, FPT không lặp
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert saved["dropped"] == ["XYZ"] and saved["info"]["PVS"]["board"] == "HNX"

    calls = md.calls
    assert resolve_universe(md, tokens, cache) == syms and md.calls == calls   # dùng rổ đã chốt
    resolve_universe(md, ["FPT"], cache)                                       # đổi SYMBOLS → lấy lại
    assert md.calls > calls
    with pytest.raises(RuntimeError):
        resolve_universe(md, ["XYZ"], tmp_path / "u2.json")


def test_metrics_spread_source_and_book_cost(tmp_path):
    st = Storage(tmp_path / "t.db")
    st.insert_quotes([normalize_quote({"symbol": "FPT", "trading_time": "2026/11/16 10:00:00",
                                       "bid_prices": [99_900], "bid_volumes": [1000],
                                       "ask_prices": [100_100], "ask_volumes": [1000]})])
    st.insert_trades([normalize_trade({"symbol": "FPT", "trading_time": "2026/11/16 10:00:01",
                                       "price": 100_000, "quantity": 100})])
    st.upsert_daily([{"symbol": "FPT", "trading_date": f"2026-10-{d:02d}", "open": 1e5, "high": 1e5,
                      "low": 1e5, "close": 1e5 + d * 100, "volume": 1e6, "value": 1e11} for d in range(1, 25)])
    m = compute_symbol_metrics(st, "FPT")
    assert m.spread_source == "none" and m.last_price == 100_000 and m.adv == 1e6
    st.upsert_spread_daily([{"symbol": "FPT", "trading_date": "2026-11-16", "source": "quote",
                             "spread_bps": 20.0, "n_obs": 5000}])
    m = compute_symbol_metrics(st, "FPT")
    assert m.spread_source == "quote" and m.spread_bps == 20.0 and m.half_spread_bps == 10.0
    bk = latest_book_cost(st, "FPT", "buy", 500)
    assert bk["mid"] == 100_000 and bk["result"].avg_price == 100_100
