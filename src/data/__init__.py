"""Lớp dữ liệu: chuẩn hóa → lưu trữ → truy xuất.

- schema:     bảng SQLite (quotes, trades, bars_1m, daily, collector_log)
- cleaning:   thời gian → Asia/Ho_Chi_Minh, ép kiểu, băm khử trùng, đếm tin đến muộn
- storage:    đọc/ghi SQLite (WAL), xuất mẫu CSV cho data_sample/
- collector:  nhận streaming → đệm → ghi theo lô
- historical: kéo nến 1 phút & nến ngày qua REST
"""
