# Mẫu dữ liệu thật

`universe.json` — rổ mã đã chốt: các mã theo dõi, nguồn (VN30 hay thêm thủ công), sàn, mã bị loại và thời điểm chốt.

Các file `quotes_<MÃ>.csv`, `trades_<MÃ>.csv`, `bars_1m_<MÃ>.csv`, `daily_<MÃ>.csv` ở đây là
~200 dòng gần nhất của mã đầu tiên trong `SYMBOLS`, được **tự động xuất** sau mỗi lần chạy
`scripts/fetch_history.py` và `scripts/run_daily.py`. Lược đồ cột: xem `docs/data.md`.

Toàn bộ dữ liệu nằm trong `storage/market.db` (không đưa lên git vì dung lượng).
