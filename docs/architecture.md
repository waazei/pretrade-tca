# Kiến trúc

```
SSI FastConnect v3 (ssi-sdk)
 ├─ REST  get_ohlc_all (1m, 1d) ─────────► ssi_api.client.fetch_ohlc ─► data.historical ─┐
 └─ WebSocket trade + quote (cần OTP) ───► ssi_api.client.run_stream ─► data.collector ──┤
                                                                                         ▼
                                                  data.cleaning ──► data.storage (SQLite, WAL)
                                                                                         │
                 finance.* (spread · book · impact · volume_profile · schedule · simulate) │
                                                                                         ▼
                 analytics.* (metrics · calibration · evaluation · ranking) ──► app.streamlit_app
```

| Lớp | Thư mục | Trách nhiệm |
|---|---|---|
| Kết nối | `src/ssi_api/` | đọc `.env`, đăng nhập (OTP khi streaming), gọi REST, nhận WebSocket |
| Dữ liệu | `src/data/` | chuẩn hóa, khử trùng, lưu SQLite, xuất mẫu |
| Tài chính | `src/finance/` | hàm thuần (không I/O) → kiểm thử độc lập |
| Phân tích | `src/analytics/` | ghép dữ liệu + hàm tài chính thành kết quả cho người dùng |
| Giao diện | `src/app/` | Streamlit, chỉ đọc DB → vẫn chạy khi mất mạng, hiển thị tuổi dữ liệu |

**Quyết định thiết kế**
- Dùng SDK chính thức thay vì tự gọi HTTP: đúng chuẩn xác thực/OTP, có sẵn retry, giới hạn tần suất, tự kết nối lại.
- Tách lớp tài chính khỏi dữ liệu: test không cần mạng hay tài khoản.
- SQLite thay CSV: khử trùng bằng UNIQUE, truy vấn theo mã/ngày, một file dễ sao lưu.
- Không dùng nhóm API giao dịch/tài khoản: đúng yêu cầu an toàn; mọi "thực thi" đều là mô phỏng.

**Vận hành hằng ngày (cần ≥ 10 phiên)**

| Giờ | Lệnh |
|---|---|
| 08:50 | Task Scheduler chạy `scripts/run_daily.py` (đăng ký bằng `scripts/schedule_windows.ps1`) — duyệt OTP nếu được hỏi |
| 08:50–15:05 | thu sổ lệnh + khớp lệnh realtime |
| 15:05 | cùng tiến trình: kéo nến/VWAP lịch sử → tính spread theo ngày → xuất mẫu → ghi `logs/` |
| bất kỳ | `streamlit run src/app/streamlit_app.py` · `python scripts/calibrate.py` |
