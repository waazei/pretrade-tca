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
2. **Ước lượng** từ nến 1 phút: `max(1 bước giá, Abdi–Ranaldo)` rồi **cộng phần bù hiệu chỉnh**, không thấp hơn 1 bước giá.

| Thành phần | Công thức |
|---|---|
| Sàn bước giá | tick/giá × 10⁴; HOSE: <10.000đ → 10đ, 10.000–49.950đ → 50đ, ≥50.000đ → 100đ; HNX/UPCOM: 100đ |
| Abdi & Ranaldo (2017) | s² = 4·E[(c_t − η_t)(c_t − η_{t+1})], c = log close, η = (log H + log L)/2; âm → 0 |
| Corwin & Schultz (2012) | α = (√(2β) − √β)/(3 − 2√2) − √(γ/(3 − 2√2)), S = 2(e^α − 1)/(1 + e^α); âm → 0 (dùng để so sánh) |
| Phần bù hiệu chỉnh | median(spread thật − ước lượng) (bps) theo nhóm thanh khoản (tam phân vị GTGD 20 phiên); <5 cặp → phần bù chung |

Chỉ dùng nến/quote trong khớp lệnh liên tục **theo sàn**: HOSE 09:15–11:29 (09:00–09:15 là ATO), HNX 09:00–11:29
(HNX không có ATO), chiều 13:00–14:29 cho cả hai (`continuous_mask(ts, board)`). Trước đây mask chung 09:15 loại nhầm
khung 09:00–09:14 của HNX, chiếm 7,7% khối lượng khớp liên tục của 27 mã HNX. Khi mở khung này, mỗi phiên HNX có thêm
khoảng 60–76 quote; spread trung vị gần như không đổi, trung bình tăng 1–3,5 bps vì đầu phiên spread rộng hơn. Cặp nến
không nối qua nghỉ trưa/qua ngày. Kiểm chứng (`scripts/calibrate.py`):
MAE, lệch trung bình, sai số tương đối, tương quan thứ hạng Spearman giữa spread ước lượng và thật trên các (mã, phiên) có cả hai.

**Vì sao dùng phép cộng thay vì phép nhân.** Khoảng 90% cặp có ước lượng đúng bằng 1 bước giá, còn spread thật = 1 bước
giá + phần vượt (sổ lệnh thưa, chênh 2 bước giá). Sai lệch vì thế có dạng cộng. Hệ số nhân fit theo nhóm bị kéo bởi
các mã giá thấp, nơi 1 bước giá đã rất lớn tính theo bps. Khi nhân hệ số này cho mọi mã trong nhóm, sai số tuyệt đối
bị thổi phồng.

**Kiểm định ngoài mẫu** (`out_of_sample_spread`, xuất `report/evidence/spread_oos.csv`): expanding window theo ngày.
Với mỗi phiên d, phần bù chỉ được fit bằng các phiên trước d rồi đo sai số trên d; gộp mọi phiên test. Kết quả trên
904 cặp test (12 phiên sổ lệnh tới 23/11, khung liên tục theo sàn):

| Cách | MAE tất cả | MAE nhóm thấp | Lệch TB |
|---|---|---|---|
| Ước lượng thô | 4,10 | 9,32 | −3,97 |
| Thô × hệ số nhân (cách cũ) | 4,61 | 12,63 | −0,14 |
| Thô + bù cộng (đang dùng) | **3,13** | **6,77** | −1,83 |

(bps.) Phần bù fit trên toàn bộ 1.180 cặp mà app đang dùng: chung +1,70; cao +0,64; vừa +2,12; thấp +5,63 bps. Nhóm thanh khoản được gán theo GTGD 20 phiên
gần nhất. Đây là đặc tính ổn định của mã, không dùng thông tin spread của phiên test.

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
- **k = 0.6**: nằm trong vùng 0.3–1.0 của các nghiên cứu thực nghiệm; giao diện luôn dùng giá trị này. k hiệu chuẩn *proxy* (mục 6) chỉ dùng để kiểm chứng, không còn là lựa chọn trên giao diện.
- **Độ nhạy theo giả định**: ô chi phí hiển thị thêm tổng chi phí khi k = 0.3 và k = 1.0 (tác động tỷ lệ thuận với k). Đây là kịch bản giả định, không phải khoảng tin cậy thống kê.
- **Cảnh báo ngoại suy**: khi Q/ADV > 20% (hạng "rất lớn", Kissell 2013), lệnh nằm ngoài vùng mà dạng √ thường được ước lượng; giao diện cảnh báo con số chỉ mang tính tham khảo và nên chia lệnh qua nhiều phiên.

**Kyle λ** (1985): OLS `ret_bps_t = α + λ·SignedFlow_t(tỷ VND) + ε` trên nến 1 phút cùng ngày; dấu khối lượng theo
quy tắc tick (close − open, fallback close − close₋₁). λ cao → giá nhạy với dòng lệnh → thanh khoản kém.

**Amihud** (2002): `ILLIQ = mean(|r_t| / Value_t) × 10⁹` — biến động giá trên mỗi 1 tỷ VND giao dịch.

## 4. Hồ sơ khối lượng & lịch chia lệnh (`finance/volume_profile.py`, `finance/schedule.py`)

- Phiên được chia thành 17 khung 15 phút (09:00…11:15, 13:00…14:30) khớp cấu trúc ATO/liên tục/ATC.
- Lần khớp chốt phiên mà SSI đóng dấu đúng 11:30 và 14:45 (khớp **ATC**) được gộp vào khung cuối của phiên
  (11:15 và 14:30); nến sau 14:45 (giao dịch thỏa thuận) bị loại.
- Với mỗi ngày: tỷ trọng = KL khung / KL ngày; hồ sơ = **median** qua các ngày (bền với phiên bất thường), chuẩn hóa tổng = 1.
- **Khối lượng lệnh**: Q = làm tròn(giá trị lệnh / giá, lô 100), tối thiểu 1 lô, tính **một lần** và dùng chung cho chi phí,
  ăn sổ lệnh, VWAP, POV (`round_order_qty`).
- **Lịch VWAP**: số lô khungᵢ = phần nguyên của (Q/100) · tỷ trọngᵢ (trong cửa sổ, chuẩn hóa lại). Các lô còn thiếu cấp cho khung
  có phần thập phân lớn nhất (phương pháp phần dư lớn nhất). Mọi lệnh con là bội số 100 và lệch khỏi Q·tỷ trọngᵢ dưới 1 lô.
  VWAP không có trần tham gia; `participation_breaches` liệt kê các khung vượt trần đã chọn để giao diện cảnh báo.
- **Lịch POV**: Qᵢ = min(còn lại, participation × KL kỳ vọng khungᵢ) làm tròn lô; hết cửa sổ còn dư → cảnh báo.
- **Tỷ lệ tham gia cần thiết** = Q / KL kỳ vọng trong cửa sổ.
- **Tỷ lệ tham gia tối ưu** (`finance/impact.py: optimal_participation`): thực hiện Q với tỷ lệ tham gia ρ mất T = q/ρ phiên
  (q = Q/ADV). Tác động = k·σ·√ρ (trùng §3 khi T = 1 phiên); rủi ro giá trôi khi còn giữ phần lệnh chưa khớp, giảm tuyến
  tính = σ·√(T/3) (Almgren & Chriss 2000). Cực tiểu `k·σ·√ρ + λ·σ·√(q/(3ρ))` cho nghiệm đóng **ρ\* = λ·√(q/3)/k**
  (σ triệt tiêu), chặn trong 5–50%, làm tròn 1%. *Cân bằng*: λ = 1 (kỳ vọng + 1 độ lệch chuẩn); *Cần xong nhanh*: λ = 2.
  Lệnh càng lớn so với ADV hoặc càng ngại rủi ro thì ρ\* càng cao; mã càng dễ bị tác động (k lớn) thì ρ\* càng thấp.
  λ là khẩu vị rủi ro, k là giả định, nên ρ\* là tối ưu theo mô hình. Test kiểm tra nghiệm đóng trùng cực tiểu tìm bằng lưới.

**Ngưỡng Q/ADV** (Kissell 2013, thông lệ bàn giao dịch): <1% không đáng kể; 1–5% vừa (một buổi); 5–20% lớn (cả ngày);
>20% rất lớn (nhiều phiên / thỏa thuận — HOSE cho phép thỏa thuận từ 20.000 cp).

## 5. Mô phỏng thực thi (`finance/simulate.py`)

Giả định: trong mỗi khung, lệnh con khớp ở **VWAP của khung** + `taker_cost_bps` (mặc định nửa spread),
khối lượng khớp ≤ `max_participation` × KL thị trường của khung; phần chưa khớp dồn sang khung sau.
Thước đo: trượt so với giá arrival và so với **VWAP ngày** (tính từ dữ liệu khớp; có thể đối chiếu với trường `avg` trong tin khớp lệnh của SSI).

So sánh "rải theo lịch" với "dồn toàn bộ ở khung đầu" đo **độ bám VWAP ngày (tracking error)** và **tỷ lệ khớp**. Đây không
phải số tiền tiết kiệm được. Lịch VWAP được dựng từ hồ sơ khối lượng, nên bám VWAP ngày sát hơn là kỳ vọng theo thiết kế.
Mô phỏng không có phản ứng giá do chính lệnh, nên không thể đo phần tác động mà việc rải lệnh tránh được. Ở mã thanh khoản
mỏng, lịch rải còn khớp *ít hơn* dồn lệnh: lệnh dồn ở đầu phiên có cả ngày để khớp dần, còn phần cuối của lịch rải hết giờ.

## 6. Hiệu chuẩn k (`analytics/calibration.py`)

Quan sát = (mã, ngày, khung 15'): `y = |lợi suất khung| (bps)`, `x = σ_daily·sqrt(V_khung/ADV)·10⁴`
với σ, ADV tính từ **dữ liệu trước ngày quan sát** (không nhìn trước). `k = Σxy/Σx²` (OLS qua gốc), kèm `median(y/x)`.
**Đây là hiệu chuẩn proxy, không phải đo tác động thị trường.** x dùng khối lượng *toàn thị trường* trong khung, không phải
lệnh mẹ (metaorder) của một nhà đầu tư. Dự án không có chuỗi khớp lệnh thật. Hồi quy vì thế đo quan hệ biến động–khối lượng:
tin tức làm giá biến động mạnh trong một khung cũng được quy cho "tác động".

Mốc so sánh: nếu giá đi ngẫu nhiên với phương sai tỷ lệ theo khối lượng, |r| = c·x·|Z| với Z ~ N(0,1) và c ≈ 1. Khi đó
k_OLS ≈ c·E|Z| = c·√(2/π) ≈ 0,80 và median(y/x) ≈ c·0,674, dù **không có** tác động lệnh nào. Dữ liệu cho k_OLS ≈ 0,68 và
median ≈ 0,53 (49.512 quan sát, 26 phiên nến), tức c ≈ 0,79–0,85. Mức này hoàn toàn giải thích được bằng biến động thông thường.
Walk-forward (18 phiên train 19/10–11/11, 8 phiên test 12/11–23/11) cũng cho thấy k hiệu chuẩn (0,68) dự báo |lợi suất
khung| ngoài mẫu **không tốt hơn** k = 0,6 mặc định: MAE 26,03 so với 25,62 bps (15.171 quan sát test).
Vì vậy k hiệu chuẩn chỉ nên đọc là cận trên thô / thước đo so sánh tương đối; app luôn dùng k = 0,6 theo tài liệu
(Bouchaud et al. 2018, ch. 12; Tóth et al. 2011).

## 7. Kiểm chứng (`analytics/evaluation.py`, `scripts/calibrate.py`)

1. **Walk-forward k**: train = 70% phiên đầu, test = phần còn lại; so MAE dự báo |lợi suất khung| của k hiệu chuẩn
   với k = 0.6. Kết quả lưu `report/evidence/`.
2. **Mô phỏng chia lệnh**: hồ sơ KL ước lượng từ phiên train; trên từng phiên test mô phỏng lệnh = 2% ADV theo lịch VWAP
   và dồn lệnh; báo cáo |độ lệch| trung bình & độ lệch chuẩn so với VWAP ngày (tracking error) và tỷ lệ khớp.
   Kết quả (124 mã, 8 phiên test): rải bám VWAP sát hơn ở 120/124 mã, median 15,3 so với 60,3 bps; tỷ lệ khớp trung bình
   98,2% so với 99,7%. Riêng 117 mã khớp ≥ 95%: median 14,9 so với 59,8 bps. 7 mã khớp dưới 95% theo lịch: BWE, LHC, PVI,
   SJS, SLS, TIG, VCS. Trước khi đổi sang chia lô theo
   phần dư lớn nhất có 16 mã như vậy, vì phần dư của mọi khung bị dồn vào khung ATC cuối phiên.
3. **Spread ước lượng vs thật**: bảng sai số trong mẫu của ước lượng thô, biểu đồ phân tán và bảng sai số **ngoài mẫu** của
   spread sau hiệu chỉnh (tab "Kiểm chứng → Spread ước lượng và thật"; `spread_accuracy.csv`, `spread_oos.csv`).
4. **Đối chiếu VWAP chính thức** (`securitiesSummary.average_price`): độ lệch VWAP tính từ nến so với VWAP SSI (độ đầy đủ dữ liệu) và trượt giá của lịch so với VWAP chính thức.
5. **Test tự động** (`pytest`): 166 test (kết quả ở `report/evidence/pytest_results.xml`) cho công thức, bảo toàn khối lượng, làm tròn lô, hiệu chỉnh spread ngoài mẫu,
   khung giờ theo sàn, xử lý thiếu dữ liệu/trùng/ngoài giờ, đóng gói dữ liệu, cơ chế dừng của bộ thu, và giả lập lỗi
   (SQLite `database is locked`, lỗi ghi nhật ký, luồng realtime `failed`, rớt mạng rồi nối lại), tỷ lệ tham gia tối ưu, và
   nguồn realtime của giao diện (giới hạn 5 mã, thử kết nối lại, giữ ảnh chụp sổ lệnh qua lần khởi động lại).

Bằng chứng chỉ tính trên 124 mã của `data_sample/universe.json`. DGC và HAH có dữ liệu từ lần chạy thử rổ 49 mã sáng 17/11
nhưng bị loại; các file kết quả cũ của hai mã này đã được xóa khỏi `report/evidence/`.

## 8. Giới hạn tổng hợp

- Thanh khoản ẩn, thỏa thuận, lô lẻ ngoài mô hình; HOSE chỉ 3 mức giá.
- k hiệu chuẩn là proxy biến động–khối lượng, không nhận dạng được tác động của lệnh; số phiên tự thu ít → khoảng tin cậy rộng.
- Mô phỏng trên dữ liệu quá khứ không chứa phản ứng với chính lệnh của người dùng → chỉ đo độ bám VWAP và tỷ lệ khớp.
- Spread ước lượng (cho mã thiếu sổ lệnh) có sai số ngoài mẫu lớn nhất ở nhóm thanh khoản thấp.
- Phiên 17/11 của 77 mã chỉ có sổ lệnh từ 11:12. Đo được spread ngày đó lệch so với các phiên khác của chính các mã này
  +0,14 bps (median), so với +0,04 bps ở nhóm có đủ phiên (đo trên dữ liệu tới 20/11), nên vẫn giữ lại.
- Không phải khuyến nghị đầu tư; không đặt lệnh.
