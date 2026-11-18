"""Lớp phân tích: ghép dữ liệu + logic tài chính thành kết quả cho người dùng.

- spread_model: spread thật (sổ lệnh) / ước lượng (nến) theo ngày, kiểm chứng & hệ số hiệu chỉnh
- metrics:      tính bộ chỉ số thanh khoản/chi phí cho một mã (ADV, σ, spread, Kyle λ, Amihud…)
- calibration:  tạo tập quan sát mô phỏng & hiệu chuẩn hệ số k của luật căn bậc hai
- evaluation:   walk-forward: hiệu chuẩn trên phiên đầu, kiểm tra ngoài mẫu trên phiên sau
- ranking:      bảng "chi phí để giao dịch X đồng" cho cả rổ mã; bản đồ nhiệt spread
"""
