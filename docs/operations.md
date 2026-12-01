# Vận hành: thu dữ liệu và phát hành bộ dữ liệu

Tài liệu này dành cho người tự thu dữ liệu từ SSI. Người chỉ muốn dùng sản phẩm không cần đọc phần này: làm theo [README](../README.md) để tải bộ dữ liệu đã đóng gói sẵn.

## 1. Cấu hình SSI FastConnect

Cần một tài khoản chứng khoán SSI đã đăng ký dịch vụ FastConnect.

1. Đăng nhập [developers.ssi.com.vn](https://developers.ssi.com.vn), vào **Quản lý API Key**, tạo cặp **API Key** và **API Secret**. Dự án chỉ đọc dữ liệu thị trường nên không cần Private Key (khóa này chỉ dùng để đặt lệnh).
2. Tạo file `.env` ở thư mục gốc từ mẫu `.env.example` (Windows: `Copy-Item .env.example .env`; macOS: `cp .env.example .env`) rồi điền:

   ```ini
   SSI_API_KEY=khoa_cua_ban
   SSI_API_SECRET=bi_mat_cua_ban
   SYMBOLS=VN100,HNX30,VHC,ANV,PVI
   ```

   `SYMBOLS` nhận mã lẻ và tên rổ chỉ số, phân cách bằng dấu phẩy. Lần chạy đầu, rổ được tra với SSI rồi chốt vào `data_sample/universe.json`; các lần sau dùng lại đúng danh sách này. Muốn lấy lại thành phần rổ, đổi `SYMBOLS` hoặc chạy `python scripts/fetch_history.py --refresh-universe`.
3. Kiểm tra: `python scripts/check_connection.py`. Thấy `Đăng nhập : OK` và số mã trong rổ là cấu hình đúng.

`.env` và `storage/token.json` chứa thông tin đăng nhập. Cả hai đã bị `.gitignore` chặn, không chia sẻ dưới bất kỳ hình thức nào.

## 2. Thu dữ liệu

| Lệnh | Việc làm | Khi nào |
|---|---|---|
| `python scripts/fetch_history.py` | Nến 1 phút 30 ngày, nến ngày 120 ngày, VWAP chính thức (REST, không cần OTP) | Một lần lúc đầu; `--only-missing` để bổ sung mã còn thiếu |
| `python scripts/run_daily.py` | Thu sổ lệnh và khớp lệnh qua WebSocket tới 15:05, sau đó kéo lịch sử của ngày, tính spread, xuất mẫu | Mỗi ngày giao dịch, trước 9:00 |
| `python scripts/calibrate.py` | Hiệu chuẩn và kiểm chứng, ghi `report/evidence/` | Khi đã có đủ phiên |

**OTP.** Streaming yêu cầu OTP: mở app SSI iBoard và duyệt yêu cầu đăng nhập (Smart OTP), hoặc gõ mã SMS vào cửa sổ lệnh. Phiên được lưu ở `storage/token.json` và tự gia hạn, nên các script chạy sau trong ngày không cần OTP nữa.

**Khi luồng realtime báo lỗi.** Nếu SDK không tự kết nối lại được (thường là phiên cần OTP mới), bộ thu dừng ngay và ghi `stream_failed` vào `collector_log`; giao diện hiện "Luồng realtime lỗi" màu đỏ. `run_daily.py` vẫn chờ tới giờ đóng cửa để kéo lịch sử. Muốn thu tiếp phần còn lại của phiên: xóa `storage/token.json`, chạy lại `python scripts/run_daily.py` và duyệt OTP. Khoảng dữ liệu bị mất nằm giữa sự kiện `stream_failed` và `start` kế tiếp; các lần rớt mạng ngắn được ghi ở `data_gap`.

**Một phiên trên mỗi API key.** Trong lúc `run_daily.py` đang thu (9:00–15:05), không chạy thêm script SSI nào khác; phiên mới có thể làm phiên đang thu bị đăng xuất.

**An toàn khi dừng.** Bộ thu chạy trong một luồng riêng; luồng chính tự canh giờ dừng. Nếu bộ thu không dừng trong 90 giây sau 15:05, chương trình ghi stack của các luồng vào log, ghi nốt dữ liệu đệm rồi vẫn chạy bước sau đóng cửa. Nhật ký mỗi ngày ở `logs/run_daily_YYYYMMDD.log`.

## 3. Chạy tự động

**Windows (Task Scheduler):**

```powershell
powershell -ExecutionPolicy Bypass -File scripts\schedule_windows.ps1            # 08:40, thứ 2–6
powershell -ExecutionPolicy Bypass -File scripts\schedule_windows.ps1 -At 8:30AM # đổi giờ
Start-ScheduledTask -TaskName "TCA-VN daily"                                     # chạy ngay
Disable-ScheduledTask -TaskName "TCA-VN daily"                                   # tạm dừng
Unregister-ScheduledTask -TaskName "TCA-VN daily" -Confirm:$false                # gỡ bỏ
```

Tác vụ chạy trong cửa sổ lệnh hiển thị, tự đánh thức máy khỏi chế độ ngủ, chạy bù nếu lỡ giờ và không bao giờ chạy hai bản cùng lúc. Máy tắt hẳn thì phải mở và đăng nhập Windows trước giờ chạy.

**macOS (cron):** thêm bằng `crontab -e`, với dự án đặt ngoài Desktop/Documents/Downloads:

```cron
40 8 * * 1-5 cd "$HOME/pretrade-tca" && mkdir -p logs && .venv/bin/python scripts/run_daily.py >> logs/cron.log 2>&1
```

`cron` dùng giờ của máy, cần quy đổi nếu máy không đặt múi giờ UTC+7. Hẹn giờ đánh thức máy bằng `sudo pmset repeat wakeorpoweron MTWRF 08:35:00`. Lịch chạy ngầm nên chỉ dùng được Smart OTP.

## 4. Phát hành bộ dữ liệu

Khi đã thu xong và bộ thu không chạy:

```bash
python scripts/make_snapshot.py
```

Script sao chép `storage/market.db` bằng `VACUUM INTO` (nội dung giữ nguyên, chỉ dồn trang trống), đối chiếu số dòng từng bảng theo từng phiên giữa bản sao và DB gốc, chạy `PRAGMA quick_check`, rồi nén thành `dist/tca-vn-data.zip` kèm `manifest.json` (số dòng theo phiên, SHA-256 của DB) và `spread_calibration.json`. Không có `.env` hay `token.json` trong file này.

Đăng lên GitHub: vào trang repo → **Releases** → **Draft a new release** → đặt tag (ví dụ `data-2026-11-23`) → kéo thả `dist/tca-vn-data.zip` vào mục *Assets* → **Publish release**. Giữ nguyên tên file `tca-vn-data.zip`. `load_snapshot.py` tải cố định từ bản `data-v1` (`releases/download/data-v1/tca-vn-data.zip`); khi phát hành bộ dữ liệu mới, đổi `RELEASE_URL` trong script cho khớp tag mới.

Nên chạy `python scripts/calibrate.py` trên đúng DB vừa đóng gói và commit thư mục `report/evidence/`, để kết quả người dùng tự tính lại trùng với kết quả trong repo.
