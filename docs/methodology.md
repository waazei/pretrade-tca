# Phương pháp tính toán

Tài liệu này mô tả từng chỉ số/mô hình trong TCA-VN: công thức, nguồn tham khảo, lý do chọn ngưỡng và giới hạn.
Mã nguồn tương ứng nằm trong `src/finance/` và `src/analytics/`; mỗi hàm có test trong `tests/`.

## 1. Chênh lệch mua–bán (`finance/spread.py`)

| Chỉ số | Công thức | Ý nghĩa |
|---|---|---|
| mid | (Bid₁ + Ask₁)/2 | giá "công bằng" tức thời |
| quoted spread (bps) | (Ask₁ − Bid₁)/mid × 10⁴ | chi phí khứ hồi nếu lấy thanh khoản hai chiều |
| half spread | quoted/2 | chi phí tối thiểu một chiều của bên "lấy" thanh khoản |
| effective spread | 2·\|p − mid\|/mid × 10⁴ | chi phí thực tế đo từ giá khớp |
| spread theo trọng số thời gian | Σ spreadᵢ·Δtᵢ / Σ Δtᵢ | tránh thiên lệch do nhiều quote dồn lúc biến động |

Sổ chéo (Ask < Bid) hoặc thiếu Bid₁/Ask₁ bị loại trước khi tính.

## 1b. Spread khi không có sổ lệnh (`finance/spread_estimators.py`, `analytics/spread_model.py`)

Sổ lệnh chỉ có realtime, nên spread được lấy theo thứ tự ưu tiên:
1. **Thật**: median spread theo trọng số thời gian của các phiên đã thu (mỗi phiên ≥ 300 quote trong khớp lệnh liên tục).
2. **Ước lượng** từ nến 1 phút: `max(1 bước giá, Abdi–Ranaldo)` rồi nhân **hệ số hiệu chỉnh**.

| Thành phần | Công thức |
|---|---|
| Sàn bước giá | tick/giá × 10⁴; HOSE: <10.000đ → 10đ, 10.000–49.950đ → 50đ, ≥50.000đ → 100đ; HNX/UPCOM: 100đ |
| Abdi & Ranaldo (2017) | s² = 4·E[(c_t − η_t)(c_t − η_{t+1})], c = log close, η = (log H + log L)/2; âm → 0 |
| Corwin & Schultz (2012) | α = (√(2β) − √β)/(3 − 2√2) − √(γ/(3 − 2√2)), S = 2(e^α − 1)/(1 + e^α); âm → 0 (dùng để so sánh) |
| Hệ số hiệu chỉnh | median(spread thật / ước lượng) theo nhóm thanh khoản (tam phân vị GTGD 20 phiên); <5 cặp → hệ số chung |

Chỉ dùng nến khớp lệnh liên tục; cặp nến không nối qua nghỉ trưa/qua ngày. Kiểm chứng (`scripts/calibrate.py`):
MAE, lệch trung bình, sai số tương đối, tương quan thứ hạng Spearman giữa spread ước lượng và thật trên các (mã, phiên) có cả hai.

## 2. Walk-the-book (`finance/book.py`)

Ăn lần lượt các mức giá hiện có (mua: Ask₁→Ask₂→…; bán: Bid₁→Bid₂→…) cho tới khi đủ Q hoặc hết độ sâu.
`cost_bps = sign·(avg_fill − mid)/mid × 10⁴` (dương = tốn phí cho cả hai chiều). Phần vượt độ sâu được báo
`unfilled` — với HOSE (3 mức) đây là tín hiệu cần chia lệnh.

## 3. Tác động thị trường — luật căn bậc hai (`finance/impact.py`)

```
Impact_bps = k · σ_daily · sqrt(Q / ADV) · 10⁴
Cost_bps   = half_spread_bps + Impact_bps
```
- σ_daily: độ lệch chuẩn log-return ngày, cửa sổ 20 phiên; ADV: khối lượng bình quân 20 phiên.
- Dạng hàm √ được ghi nhận bền vững trên nhiều thị trường (Almgren et al. 2005; Tóth et al. 2011; Bouchaud et al. 2018).
- **k mặc định 0.6**: nằm trong vùng 0.3–1.0 của các nghiên cứu thực nghiệm; dự án cho phép hiệu chuẩn lại (mục 7).

**Kyle λ** (1985): OLS `ret_bps_t = α + λ·SignedFlow_t(tỷ VND) + ε` trên nến 1 phút cùng ngày; dấu khối lượng theo
quy tắc tick (close − open, fallback close − close₋₁). λ cao → giá nhạy với dòng lệnh → thanh khoản kém.

**Amihud** (2002): `ILLIQ = mean(|r_t| / Value_t) × 10⁹` — biến động giá trên mỗi 1 tỷ VND giao dịch.

## 4. Hồ sơ khối lượng & lịch chia lệnh (`finance/volume_profile.py`, `finance/schedule.py`)

- Phiên được chia thành 17 khung 15 phút (09:00…11:15, 13:00…14:30) khớp cấu trúc ATO/liên tục/ATC.
- Lần khớp chốt phiên mà SSI đóng dấu đúng 11:30 và 14:45 (khớp **ATC**) được gộp vào khung cuối của phiên
  (11:15 và 14:30); nến sau 14:45 (giao dịch thỏa thuận) bị loại.
- Với mỗi ngày: tỷ trọng = KL khung / KL ngày; hồ sơ = **median** qua các ngày (bền với phiên bất thường), chuẩn hóa tổng = 1.
- **Lịch VWAP**: Qᵢ = Q · tỷ trọngᵢ (trong cửa sổ, chuẩn hóa lại), làm tròn lô 100, phần dư dồn khung cuối.
- **Lịch POV**: Qᵢ = min(còn lại, participation × KL kỳ vọng khungᵢ); hết cửa sổ còn dư → cảnh báo.
- **Tỷ lệ tham gia cần thiết** = Q / KL kỳ vọng trong cửa sổ.

**Ngưỡng Q/ADV** (Kissell 2013, thông lệ bàn giao dịch): <1% không đáng kể; 1–5% vừa (một buổi); 5–20% lớn (cả ngày);
>20% rất lớn (nhiều phiên / thỏa thuận — HOSE cho phép thỏa thuận từ 20.000 cp).

## 5. Mô phỏng thực thi (`finance/simulate.py`)

Giả định: trong mỗi khung, lệnh con khớp ở **VWAP của khung** + `taker_cost_bps` (mặc định nửa spread),
khối lượng khớp ≤ `max_participation` × KL thị trường của khung; phần chưa khớp dồn sang khung sau.
Thước đo: trượt so với giá arrival và so với **VWAP ngày** (tính từ dữ liệu khớp; có thể đối chiếu với trường `avg` trong tin khớp lệnh của SSI).

So sánh "rải theo lịch" với "dồn toàn bộ ở khung đầu" cho thấy giá trị của việc chia lệnh (độ phân tán quanh VWAP).

## 6. Hiệu chuẩn k (`analytics/calibration.py`)

Quan sát = (mã, ngày, khung 15'): `y = |lợi suất khung| (bps)`, `x = σ_daily·sqrt(V_khung/ADV)·10⁴`
với σ, ADV tính từ **dữ liệu trước ngày quan sát** (không nhìn trước). `k = Σxy/Σx²` (OLS qua gốc), kèm `median(y/x)`.
Giới hạn: dùng khối lượng gộp thay cho siêu lệnh một NĐT → k thiên cao (Bouchaud et al. 2018, ch. 12).

## 7. Kiểm chứng (`analytics/evaluation.py`, `scripts/calibrate.py`)

1. **Walk-forward k**: train = 70% phiên đầu, test = phần còn lại; so MAE dự báo |lợi suất khung| của k hiệu chuẩn
   với k = 0.6. Kết quả lưu `report/evidence/`.
2. **Giá trị chia lệnh**: hồ sơ KL ước lượng từ phiên train; trên từng phiên test mô phỏng lệnh = 2% ADV theo lịch VWAP
   và dồn lệnh; báo cáo |trượt| trung bình & độ lệch chuẩn so với VWAP ngày, tỷ lệ khớp.
3. **Spread ước lượng vs thật**: bảng sai số và biểu đồ phân tán (tab "Spread ước lượng vs thật" trong app).
4. **Đối chiếu VWAP chính thức** (`securitiesSummary.average_price`): độ lệch VWAP tính từ nến so với VWAP SSI (độ đầy đủ dữ liệu) và trượt giá của lịch so với VWAP chính thức.
5. **Test tự động** (`pytest`): 72 test cho công thức, bảo toàn khối lượng, làm tròn lô, xử lý thiếu dữ liệu/trùng/ngoài giờ.

## 8. Giới hạn tổng hợp

- Thanh khoản ẩn, thỏa thuận, lô lẻ ngoài mô hình; HOSE chỉ 3 mức giá.
- k thiên cao; số phiên tự thu ít → khoảng tin cậy rộng.
- Mô phỏng trên dữ liệu quá khứ không chứa phản ứng với chính lệnh của người dùng.
- Không phải khuyến nghị đầu tư; không đặt lệnh.
