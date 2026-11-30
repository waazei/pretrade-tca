# Dàn ý báo cáo (8–12 trang A4, không tính phụ lục) — theo Mục 12 của đề

| Phần | Nội dung | Lấy từ |
|---|---|---|
| 1. Tóm tắt điều hành | Vấn đề, người dùng, giải pháp, dữ liệu SSI, phương pháp, kết quả chính (½ trang) | README §1–2 |
| 2. Vấn đề & nhu cầu người dùng | Chi phí trượt giá của lệnh lớn; thanh khoản phân hóa; công cụ TWAP/Iceberg hiện có chỉ thực thi, không ước lượng trước | README §1 |
| 3. Thiết kế sản phẩm | Sơ đồ kiến trúc, luồng dữ liệu, chức năng, lý do chọn công nghệ | docs/architecture.md |
| 4. Dữ liệu SSI FastConnect v3 | Hàm/luồng dùng, biến, tần suất, lưu trữ, làm sạch, từ điển dữ liệu | docs/data.md, data_sample/ |
| 5. Phương pháp | Spread, walk-the-book, luật căn bậc hai & k, Kyle λ, Amihud, hồ sơ khối lượng, VWAP/POV, ngưỡng Q/ADV | docs/methodology.md |
| 6. Triển khai sản phẩm | Ảnh chụp 5 khu vực giao diện, quy trình dùng, xử lý lỗi & trạng thái dữ liệu | app |
| 7. Kiểm thử & kết quả | pytest; spread ước lượng thô vs thật trong mẫu (spread_accuracy.csv) và spread sau hiệu chỉnh **ngoài mẫu** (spread_oos.csv: thô / bù cộng / hệ số nhân cũ); walk-forward k (MAE, ghi rõ k là proxy); rải lệnh vs dồn lệnh: **tracking error so với VWAP + tỷ lệ khớp**, không gọi là chi phí tiết kiệm; các lỗi đã thử (OTP không duyệt, mất kết nối, thiếu dữ liệu) | report/evidence/ (do scripts/calibrate.py sinh), logs/ |
| 8. Hạn chế & sử dụng có trách nhiệm | HOSE 3 mức giá; k là proxy biến động–khối lượng (mốc bước ngẫu nhiên ≈ 0,80), không đo tác động lệnh thật; ít phiên; mô phỏng không có phản ứng giá; sổ lệnh là ảnh chụp; không phải khuyến nghị đầu tư, không đặt lệnh | README §Giới hạn, docs/methodology.md §6, §8 |
| 9. Hướng phát triển | Mô hình tác động theo thời gian, khoảng tin cậy bootstrap, cảnh báo khi thanh khoản thuận lợi | — |
| 10. Kết luận | Giá trị tạo ra, bài học kỹ thuật/tài chính | — |
| Phụ lục | Từ điển dữ liệu, công thức, kết quả kiểm thử, hướng dẫn cài đặt, link mã nguồn/video | docs/, README |

Tên tệp nộp: `MSSV_HoTen_NEOAPI_FinTech.zip` · `MSSV_HoTen_BaoCao.pdf/docx` · `MSSV_HoTen_Demo.mp4`
