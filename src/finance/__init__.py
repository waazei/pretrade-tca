"""Lớp logic tài chính — các hàm thuần (pure), có kiểm thử tự động.

- spread:          spread niêm yết / hiệu dụng (bps)
- spread_estimators: spread không cần sổ lệnh — sàn bước giá, Abdi–Ranaldo, Corwin–Schultz
- book:            "ăn" sổ lệnh (walk-the-book) với độ sâu hiện có
- impact:          Amihud (2002), Kyle λ (1985), luật căn bậc hai (Almgren et al. 2005)
- volume_profile:  hồ sơ khối lượng trong ngày (U-shape) theo khung 15 phút
- schedule:        lịch chia lệnh VWAP / POV
- simulate:        mô phỏng thực thi trên dữ liệu khớp lệnh đã ghi (không đặt lệnh thật)
"""
