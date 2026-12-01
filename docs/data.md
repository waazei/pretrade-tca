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

Giới hạn tần suất REST tự đặt **4 yêu cầu/giây** (`REST_RATE_LIMIT`). Lỗi tạm thời (429, 5xx, mất mạng, hết thời gian chờ) được thử lại tối đa 3 lần với độ trễ 1 → 2 giây, tôn trọng `Retry-After` (tối đa 10 giây); lỗi xác thực không thử lại (`ssi_api/security.py`). SDK tự kết nối lại WebSocket. Khóa API, secret, JWT và token được che (`***`) trong mọi log và trong bảng `collector_log`; `storage/token.json` được ghi nguyên tử với quyền chỉ chủ sở hữu đọc/ghi.
SSI chỉ cho **một phiên đăng nhập trên mỗi API key** → mọi script dùng lại phiên lưu ở `storage/token.json` (tự gia hạn
bằng refresh token) thay vì đăng nhập mới, để không làm rớt phiên streaming đang chạy.

## Các phiên sổ lệnh trong DB

Tất cả các phiên được thu qua WebSocket của SSI FastConnect.

| Phiên | Mã có sổ lệnh | Khớp lệnh |
|---|---|---|
| 04, 06, 09–13/11/2026 | 97 mã HOSE | không có |
| 17/11 | 49 mã từ 09:29; 124 mã từ 11:12 | có |
| 18/11 trở đi | 124 mã, cả phiên | có |

## Lược đồ SQLite (`storage/market.db`)

Mọi `ts` là ISO-8601 múi giờ **Asia/Ho_Chi_Minh** (`2026-11-17T09:15:03+07:00`); `trading_date` dạng `YYYY-MM-DD`; giá VND, khối lượng cổ phiếu.

| Bảng | Cột chính | Khóa |
|---|---|---|
| `quotes` | symbol, ts, trading_date, bid_px1..10, bid_vol1..10, ask_px1..10, ask_vol1..10, received_at | `msg_hash` UNIQUE |
| `trades` | symbol, ts, trading_date, last_price, last_vol, total_vol, avg_price (VWAP ngày của SSI), side (B/S/U), received_at | `msg_hash` UNIQUE |
| `bars_1m` | symbol, ts, trading_date, open, high, low, close, volume, value | (symbol, ts) |
| `daily` | symbol, trading_date, open, high, low, close, volume, value, vwap (chính thức) | (symbol, trading_date) |
| `spread_daily` | symbol, trading_date, source ('quote' thật / 'est' ước lượng), spread_bps, n_obs, tick_bps, ar_bps, cs_bps | (symbol, trading_date, source) |
| `collector_log` | ts, event (start / heartbeat / connection / data_gap / stream_failed / stream_error / db_error / db_recovered / stop / history_* / spread_recomputed), detail | — |

## Chất lượng dữ liệu — cách xử lý

| Tình huống | Xử lý (mã nguồn) |
|---|---|
| Kyle λ không xác định | dòng lệnh có dấu không biến thiên (mã nằm trần/sàn cả kỳ) → λ = NaN thay vì lỗi ma trận suy biến |
| Thiếu trường / sai kiểu | `to_float` → NULL; tin không có giá/khối lượng hoặc sổ lệnh trống → bỏ, đếm `dropped` (`data/cleaning.py`) |
| Giá dạng chữ (ATO/ATC) | không phải số → bỏ tin |
| Số không hữu hạn, giá âm | "nan"/"inf" → NULL; giá ≤ 0, khối lượng/giá trị âm → bỏ bản ghi |
| Nến bất thường | High < Low, hoặc Open/Close ngoài [Low, High] → bỏ; open/high/low = 0 coi là thiếu (NULL), không coi là giá 0; số nến bị loại ghi vào `collector_log` (`bars_dropped`) |
| Timestamp hỏng | epoch quá lớn (OverflowError/OSError) hoặc lệch vào tương lai > 1 ngày → bỏ; chuỗi có múi giờ (UTC…) đổi về giờ VN |
| Nhiều định dạng thời gian | `parse_any_ts`: epoch s/ms, chuỗi ngày giờ, chỉ giờ → ISO +07:00; lệch vào tương lai → loại |
| Trùng lặp | băm nội dung `msg_hash` + `INSERT OR IGNORE`; nến dùng khóa chính (upsert) |
| Đến muộn | `received_at − ts` > 30s → đếm `late`, ghi vào heartbeat |
| Mất kết nối | SDK tự kết nối lại; mọi sự kiện kết nối ghi vào `collector_log`; khi nối lại ghi `data_gap` (số giây mất dữ liệu); >120s không có tin → cảnh báo |
| Luồng realtime hỏng hẳn | SDK báo trạng thái `failed` (vd. phiên cần OTP mới) → bộ thu dừng ngay, ghi `stream_failed`, ghi nốt bộ đệm; `run_daily.py` vẫn chờ tới giờ đóng cửa rồi kéo lịch sử. Giao diện hiện "Luồng realtime lỗi" màu đỏ |
| Ghi DB lỗi (`database is locked`…) | lô chỉ bị xóa khỏi bộ nhớ sau khi SQLite commit; lô lỗi được ghi lại ở lần flush sau (an toàn nhờ `msg_hash` + INSERT OR IGNORE); ghi `db_error` / `db_recovered`. Bộ đệm chờ có trần 500.000 tin mỗi loại, vượt thì bỏ tin cũ nhất và đếm `lost`. Lỗi khi ghi nhật ký không làm chết luồng ghi |
| Trạng thái "đang nhận" | chỉ hiển thị khi bộ thu còn heartbeat **và** có quote/khớp lệnh mới trong 3 phút (`data/status.py`); heartbeat mà không có tin → "chưa có tin mới N phút" |
| Ngoài giờ giao dịch | `assign_bin` trả NaN → không vào hồ sơ khối lượng |
| Sổ chéo (Ask < Bid) | loại khi tính spread |
| Phiên định kỳ ATO/ATC | spread chỉ tính trong khớp lệnh liên tục theo sàn: HOSE 09:15–11:29, HNX 09:00–11:29; chiều 13:00–14:29 |
| Phiên thu thiếu | ngày có < 300 quote/mã không được coi là spread thật (dùng ước lượng) |
| Mã ngoài rổ | DGC, HAH (rổ 49 mã chạy thử sáng 17/11) còn trong DB; `in_universe()` loại khỏi giao diện và bằng chứng |
| Sổ lệnh đã cũ | sổ lệnh mới nhất cũ hơn 2 phút → giao diện ghi "ảnh chụp lịch sử lúc …" thay vì "khớp ngay" |
| OTP không được duyệt | `run_daily.py` bỏ qua phần realtime, vẫn kéo lịch sử sau 15:05; ghi `realtime_skipped` vào log |
