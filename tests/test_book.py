import pytest

from finance.book import levels_from_row, visible_depth_value, walk_the_book


def test_levels_from_row_buy_sorted_ascending(quote_row):
    lv = levels_from_row(quote_row, "buy")
    assert [p for p, _ in lv] == [100_100, 100_200, 100_300]


def test_levels_from_row_sell_sorted_descending(quote_row):
    lv = levels_from_row(quote_row, "sell")
    assert [p for p, _ in lv] == [99_900, 99_800, 99_700]


def test_levels_skip_empty(quote_row):
    row = dict(quote_row); row["ask_px2"] = None
    assert len(levels_from_row(row, "buy")) == 2


def test_walk_the_book_full_fill(quote_row):
    lv = levels_from_row(quote_row, "buy")
    r = walk_the_book(lv, 2_500, mid=100_000, side="buy")
    # 1000@100.100 + 1500@100.200 = 100.1M + 150.3M = 250.4M / 2500 = 100.160
    assert r.filled_qty == 2_500 and r.unfilled_qty == 0
    assert r.avg_price == pytest.approx(100_160)
    assert r.cost_bps == pytest.approx(16.0)
    assert r.levels_used == 2


def test_walk_the_book_partial_fill(quote_row):
    lv = levels_from_row(quote_row, "sell")
    r = walk_the_book(lv, 10_000, mid=100_000, side="sell")
    assert r.filled_qty == 6_000 and r.unfilled_qty == 4_000
    assert r.fill_ratio == pytest.approx(0.6)
    # bán: chi phí dương khi giá khớp < mid
    assert r.cost_bps > 0


def test_walk_the_book_zero_qty_raises(quote_row):
    with pytest.raises(ValueError):
        walk_the_book(levels_from_row(quote_row, "buy"), 0)


def test_visible_depth_value(quote_row):
    lv = levels_from_row(quote_row, "buy")
    assert visible_depth_value(lv) == pytest.approx(1000 * 100_100 + 2000 * 100_200 + 3000 * 100_300)
