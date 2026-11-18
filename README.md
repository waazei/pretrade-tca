# TCA-VN — Ước lượng chi phí thực thi & lịch chia lệnh cho lệnh lớn trên TTCK Việt Nam

> Đồ án cá nhân cuối kỳ · Gói phần mềm ứng dụng cho tài chính 1 · Dữ liệu: **SSI FastConnect v3**
> ⚠️ Công cụ phân tích học thuật — **không phải khuyến nghị đầu tư**, **không đặt lệnh thật**.

## 1. Vấn đề

Nhà đầu tư vốn lớn, môi giới hay quỹ nhỏ khi mua/bán nhiều cổ phiếu thường **tự đẩy giá**; chi phí trượt giá
có thể lớn hơn phí giao dịch. Lệnh thuật toán (TWAP/Iceberg) ở một số CTCK chỉ *thực thi*, không trả lời trước:

> **“Đặt lệnh giá trị X vào mã Y sẽ tốn khoảng bao nhiêu bps, và nên rải lệnh thế nào trong phiên?”**

**Người dùng:** NĐT cá nhân vốn lớn, môi giới tư vấn, quản trị rủi ro quỹ nhỏ.
**Quyết định hỗ trợ:** có nên vào/ra lệnh cỡ này ở mã này; cửa sổ & lịch chia lệnh; chọn mã rẻ nhất để giao dịch một giá trị.

## 2. Chức năng

| Khối | Đầu ra |
|---|---|
| Ước lượng chi phí | bps & VND = nửa spread + tác động thị trường (luật căn bậc hai); Q/ADV; hạng quy mô lệnh |
| Spread | ưu tiên spread **thật** từ sổ lệnh đã thu; mã chưa có → **ước lượng từ nến** (bước giá, Abdi–Ranaldo) × hệ số hiệu chỉnh |
| Walk-the-book | ăn sổ lệnh ngay: giá khớp bình quân, % khớp được với độ sâu nhìn thấy |
| Lịch chia lệnh | VWAP theo hồ sơ khối lượng 15 phút; POV theo trần tham gia; tỷ lệ tham gia cần thiết |
| Thanh khoản trong ngày | bản đồ nhiệt spread theo khung 15 phút × phiên |
| Xếp hạng rổ mã | chi phí để giao dịch X đồng cho mọi mã trong rổ |
| Kiểm chứng | spread ước lượng vs thật; mô phỏng rải lệnh vs dồn lệnh so với VWAP ngày và VWAP chính thức SSI; walk-forward hiệu chuẩn k |

## 3. Cài đặt & cấu hình

```powershell
python -m venv .venv
.venv\Scripts\activate                 # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                 # macOS/Linux: cp .env.example .env
```
Điền vào `.env` **API Key** và **API Secret** tạo tại https://developers.ssi.com.vn → *Quản lý API Key*
(không cần Private Key), và rổ mã `SYMBOLS`.

**Rổ mã:** `SYMBOLS` nhận mã lẻ và tên rổ chỉ số, mặc định `VN30` + 15 midcap HOSE + 5 mã HNX ≈ 50 mã — đủ ba
nhóm thanh khoản để so sánh chi phí. Lần chạy đầu, script lấy thành phần VN30 hiện hành từ SSI, bỏ mã không tồn tại,
rồi **chốt** danh sách vào `data_sample/universe.json`; các phiên sau dùng lại đúng rổ đó để dữ liệu nhất quán
(đổi `SYMBOLS` hoặc chạy `fetch_history.py --refresh-universe` để lấy lại).

## 4. Chạy

| Bước | Lệnh | Ghi chú |
|---|---|---|
| Kiểm tra kết nối | `python scripts/check_connection.py` | in thử nến của mã đầu tiên |
| Kéo lịch sử | `python scripts/fetch_history.py` | nến 1 phút (30 ngày) + nến ngày (120 ngày); ~50 mã mất vài phút; chạy mỗi chiều sau 15:00 |
| Chạy hằng ngày | `python scripts/run_daily.py` | 08:50: thu sổ lệnh + khớp lệnh realtime (**cần OTP** lần đầu) → 15:05: kéo lịch sử, tính spread, xuất mẫu |
| Tự động hóa | `powershell -ExecutionPolicy Bypass -File scripts\schedule_windows.ps1` | đăng ký Task Scheduler chạy `run_daily.py` 08:50 thứ 2–6 |
| Giao diện | `streamlit run src/app/streamlit_app.py` | |
| Hiệu chuẩn & bằng chứng | `python scripts/calibrate.py` | ghi CSV vào `report/evidence/` |
| Kiểm thử | `pytest` | 72 test, không cần mạng |

**Đăng nhập & OTP.** Streaming của SSI v3 cần OTP (duyệt Smart OTP trên app iBoard hoặc nhập mã SMS). Sau lần đầu,
phiên đăng nhập được lưu ở `storage/token.json` và tự gia hạn bằng refresh token, nên các ngày sau thường **không cần OTP**
cho tới khi refresh token hết hạn (hạn được in ra mỗi lần chạy). SSI chỉ cho một phiên trên mỗi API key; các script đều dùng
lại phiên đã lưu nên không làm rớt nhau. `storage/token.json` là thông tin đăng nhập — không chia sẻ, không đưa lên git.

**Hướng thu dữ liệu.** Mọi chỉ số tính được từ lịch sử (nến, VWAP) có ngay sau `fetch_history.py`. Sổ lệnh chỉ thu được
realtime, nên được dùng để (1) cho spread thật ở các mã/phiên đã thu và (2) đo sai số của spread ước lượng — vài phiên là đủ;
sản phẩm vẫn chạy khi một ngày không thu được.

## 5. Cấu trúc

```
├── src/
│   ├── ssi_api/     config (.env) · client (đăng nhập/OTP, rổ mã, nến OHLC, WebSocket trade+quote)
│   ├── data/        schema · cleaning · storage (SQLite) · collector · historical
│   ├── finance/     spread · spread_estimators · book · impact · volume_profile · schedule · simulate
│   ├── analytics/   metrics · spread_model · calibration · evaluation · ranking
│   └── app/         streamlit_app.py
├── scripts/         check_connection · fetch_history · run_daily · calibrate · schedule_windows.ps1
├── tests/           kiểm thử hàm tài chính, làm sạch dữ liệu, lưu trữ
├── data_sample/     universe.json (rổ mã đã chốt) + mẫu dữ liệu thật (tự xuất khi chạy script)
├── docs/            architecture.md · data.md (nguồn, lược đồ, chất lượng) · methodology.md
├── report/          outline.md · evidence/ (do calibrate.py sinh)
├── storage/         market.db, token.json, spread_calibration.json (không đưa lên git)
└── logs/            nhật ký run_daily (không đưa lên git)
```

## 6. Phương pháp (chi tiết: `docs/methodology.md`)

- **Spread** (bps) = (Ask₁ − Bid₁)/mid × 10⁴; nửa spread = chi phí tối thiểu khi lấy thanh khoản.
- **Spread ước lượng** khi chưa có sổ lệnh: max(1 bước giá, Abdi & Ranaldo 2017) trên nến 1 phút, nhân hệ số
  thật/ước lượng đo được theo nhóm thanh khoản; Corwin & Schultz (2012) dùng để so sánh.
- **Tác động thị trường** (Almgren et al. 2005): `Impact = k · σ_ngày · √(Q/ADV) · 10⁴`, k = 0.6 mặc định, hiệu chuẩn được từ dữ liệu.
- **Kyle λ** (1985) trên nến 1 phút; **Amihud** (2002) trên nến ngày.
- **Hồ sơ khối lượng** (median theo khung 15 phút) → lịch **VWAP**; **POV** theo trần tham gia.
- **Ngưỡng Q/ADV** <1% / 1–5% / 5–20% / >20% (Kissell 2013) → gợi ý cửa sổ thực thi.
- **Kiểm chứng**: tách theo thời gian (train/test), MAE ngoài mẫu của k; rải lệnh vs dồn lệnh so với VWAP ngày.

## 7. Giới hạn đã biết

- HOSE chỉ công bố 3 mức giá → chỉ đo được thanh khoản **nhìn thấy**; lệnh ẩn, thỏa thuận, lô lẻ ngoài mô hình.
- Spread ước lượng từ nến có sai số (đo và công bố trong `report/evidence/spread_accuracy.csv`); sổ lệnh lịch sử không có sẵn.
- k hiệu chuẩn từ khối lượng gộp theo khung (không phải lệnh của một NĐT) → có xu hướng **cao hơn** thực tế.
- Số phiên tự thu ít → kết quả là **ước lượng có sai số**, không phải cam kết chi phí.
- Mô phỏng dùng dữ liệu quá khứ, không chứa phản ứng của thị trường với chính lệnh của người dùng.
- Streaming cần OTP khi phải đăng nhập mới → nếu refresh token hết hạn mà không ai duyệt OTP, ngày đó không thu được sổ lệnh.

## 8. Tài liệu tham khảo

- Almgren, R., Thum, C., Hauptmann, E., & Li, H. (2005). Direct estimation of equity market impact. *Risk*, 18(7).
- Abdi, F., & Ranaldo, A. (2017). A simple estimation of bid-ask spreads from daily close, high, and low prices. *Review of Financial Studies*, 30(12).
- Amihud, Y. (2002). Illiquidity and stock returns. *Journal of Financial Markets*, 5(1).
- Bouchaud, J.-P., Bonart, J., Donier, J., & Gould, M. (2018). *Trades, Quotes and Prices*. Cambridge University Press.
- Corwin, S. A., & Schultz, P. (2012). A simple way to estimate bid-ask spreads from daily high and low prices. *Journal of Finance*, 67(2).
- Kissell, R. (2013). *The Science of Algorithmic Trading and Portfolio Management*. Academic Press.
- Kyle, A. S. (1985). Continuous auctions and insider trading. *Econometrica*, 53(6).
- SSI Developer Portal: https://developers.ssi.com.vn · SDK Python: https://pypi.org/project/ssi-sdk/
