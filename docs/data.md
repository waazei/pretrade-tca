# Dữ liệu: nguồn, lược đồ, chất lượng

## Nguồn — SSI FastConnect v3 (SDK `ssi-sdk`)

| Nhóm | Hàm SDK | Trường dùng | OTP | Dùng cho |
|---|---|---|---|---|
| Xác thực | `Auth.authenticate()` / `authenticate(otp=…)` | access token (Bearer) | chỉ khi streaming | mọi yêu cầu |
| REST | `market_data.get_ohlc_all(symbol, 1d, …)` | open/high/low/close_price, volume, value | không | ADV, σ ngày, Amihud |
| REST | `market_data.get_ohlc_all(symbol, 1m, …)` | như trên, theo phút | không | hồ sơ khối lượng, Kyle λ, hiệu chuẩn k, mô phỏng |
| WebSocket | `streaming.subscribe_symbol_quote` | bid/ask_prices, bid/ask_volumes (HOSE 3 mức, HNX 10) | có | spread, walk-the-book, bản đồ nhiệt |
| WebSocket | `streaming.subscribe_symbol_trade` | price, quantity, side, total_volume, avg | có | mô phỏng thực thi, đối chiếu VWAP |
| REST | `market_data.get_securities_summary_historical` | average_price (VWAP chính thức theo ngày) | không | đối chiếu mô phỏng & độ đầy đủ của nến |

**Không có sổ lệnh lịch sử:** API v3 chỉ có `ohlc`, `securitiesSummary`, `securitiesByBoard`, `masterdata`, `indexList`,
`indexSummary`, `corporateActions` — sổ lệnh chỉ thu được qua WebSocket trong giờ giao dịch.

Rổ mã: `SYMBOLS` (mã lẻ + tên rổ chỉ số) → `market_data.get_securities_info_by_index` / `get_securities_info`
→ chỉ giữ cổ phiếu 3 chữ cái còn tồn tại → chốt vào `data_sample/universe.json`.

Giới hạn tần suất REST tự đặt **4 yêu cầu/giây** (`REST_RATE_LIMIT`). SDK tự thử lại có backoff và tự kết nối lại WebSocket.
SSI chỉ cho **một phiên đăng nhập trên mỗi API key** → mọi script dùng lại phiên lưu ở `storage/token.json` (tự gia hạn
bằng refresh token) thay vì đăng nhập mới, để không làm rớt phiên streaming đang chạy.

## Lược đồ SQLite (`storage/market.db`)

Mọi `ts` là ISO-8601 múi giờ **Asia/Ho_Chi_Minh** (`2026-11-17T09:15:03+07:00`); `trading_date` dạng `YYYY-MM-DD`; giá VND, khối lượng cổ phiếu.

| Bảng | Cột chính | Khóa |
|---|---|---|
| `quotes` | symbol, ts, trading_date, bid_px1..10, bid_vol1..10, ask_px1..10, ask_vol1..10, received_at | `msg_hash` UNIQUE |
| `trades` | symbol, ts, trading_date, last_price, last_vol, total_vol, avg_price (VWAP ngày của SSI), side (B/S/U), received_at | `msg_hash` UNIQUE |
| `bars_1m` | symbol, ts, trading_date, open, high, low, close, volume, value | (symbol, ts) |
| `daily` | symbol, trading_date, open, high, low, close, volume, value, vwap (chính thức) | (symbol, trading_date) |
| `spread_daily` | symbol, trading_date, source ('quote' thật / 'est' ước lượng), spread_bps, n_obs, tick_bps, ar_bps, cs_bps | (symbol, trading_date, source) |
| `collector_log` | ts, event (start/heartbeat/connection/stream_error/db_error/stop/history_*), detail | — |

## Chất lượng dữ liệu — cách xử lý

| Tình huống | Xử lý (mã nguồn) |
|---|---|
| Thiếu trường / sai kiểu | `to_float` → NULL; tin không có giá/khối lượng hoặc sổ lệnh trống → bỏ, đếm `dropped` (`data/cleaning.py`) |
| Giá dạng chữ (ATO/ATC) | không phải số → bỏ tin |
| Nhiều định dạng thời gian | `parse_any_ts`: epoch s/ms, chuỗi ngày giờ, chỉ giờ → ISO +07:00; lệch vào tương lai → loại |
| Trùng lặp | băm nội dung `msg_hash` + `INSERT OR IGNORE`; nến dùng khóa chính (upsert) |
| Đến muộn | `received_at − ts` > 30s → đếm `late`, ghi vào heartbeat |
| Mất kết nối | SDK tự kết nối lại; mọi sự kiện kết nối ghi vào `collector_log`; >120s không có tin → cảnh báo |
| Ngoài giờ giao dịch | `assign_bin` trả NaN → không vào hồ sơ khối lượng |
| Sổ chéo (Ask < Bid) | loại khi tính spread |
| Phiên định kỳ ATO/ATC | spread chỉ tính trong khớp lệnh liên tục (09:15–11:29, 13:00–14:29) |
| Phiên thu thiếu | ngày có < 300 quote/mã không được coi là spread thật (dùng ước lượng) |
| OTP không được duyệt | `run_daily.py` bỏ qua phần realtime, vẫn kéo lịch sử sau 15:05; ghi `realtime_skipped` vào log |
