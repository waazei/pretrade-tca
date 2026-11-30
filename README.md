<div align="center">

# TCA-VN

**Ước lượng chi phí thực thi và lập lịch chia lệnh cho lệnh lớn trên thị trường chứng khoán Việt Nam**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.49%2B-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io)
[![SSI FastConnect](https://img.shields.io/badge/D%E1%BB%AF%20li%E1%BB%87u-SSI%20FastConnect%20v3-1E5BB8)](https://developers.ssi.com.vn)
[![Tests](https://img.shields.io/badge/tests-124%20passed-0E9F6E)](#kiểm-thử)
[![Platform](https://img.shields.io/badge/n%E1%BB%81n%20t%E1%BA%A3ng-Windows%20%7C%20macOS-5E6B75)](#cài-đặt)

[Bắt đầu nhanh](#bắt-đầu-nhanh) ·
[Cài đặt](#cài-đặt) ·
[Sử dụng](#sử-dụng) ·
[Phương pháp](#phương-pháp) ·
[Xử lý sự cố](#xử-lý-sự-cố)

</div>

<!-- Ảnh giao diện: lưu ảnh chụp màn hình vào docs/images/app.png rồi bỏ dấu chú thích ở dòng dưới.
<p align="center"><img src="docs/images/app.png" alt="Giao diện TCA-VN" width="100%"></p>
-->

> [!IMPORTANT]
> TCA-VN là công cụ phân tích phục vụ học thuật. Kết quả không phải khuyến nghị đầu tư, và chương trình **không đặt bất kỳ lệnh thật nào**.

## Mục lục

- [Giới thiệu](#giới-thiệu)
- [Tính năng](#tính-năng)
- [Bắt đầu nhanh](#bắt-đầu-nhanh)
- [Cài đặt](#cài-đặt)
- [Sử dụng](#sử-dụng)
- [Dữ liệu](#dữ-liệu)
- [Kiến trúc](#kiến-trúc)
- [Cấu trúc thư mục](#cấu-trúc-thư-mục)
- [Phương pháp](#phương-pháp)
- [Kiểm thử](#kiểm-thử)
- [Xử lý sự cố](#xử-lý-sự-cố)
- [Giới hạn đã biết](#giới-hạn-đã-biết)
- [Tài liệu tham khảo](#tài-liệu-tham-khảo)

## Giới thiệu

Khi một nhà đầu tư mua hoặc bán khối lượng lớn, chính lệnh của họ sẽ đẩy giá đi ngược lợi ích của mình. Với các mã thanh khoản trung bình và thấp trên HOSE, HNX, khoản trượt giá này thường lớn hơn cả phí giao dịch. Một số công ty chứng khoán đã có lệnh thuật toán (TWAP, Iceberg), nhưng các công cụ đó chỉ *thực hiện* lệnh. Chúng không trả lời câu hỏi cần có **trước khi** đặt lệnh:

> *Mua 20 tỷ đồng mã X thì tốn khoảng bao nhiêu điểm cơ bản (bps), và nên rải lệnh trong phiên như thế nào?*

TCA-VN (Transaction Cost Analysis) trả lời câu hỏi đó bằng dữ liệu sổ lệnh và khớp lệnh thu từ SSI FastConnect, kết hợp với các mô hình chi phí thực thi phổ biến trong tài liệu vi cấu trúc thị trường.

**Người dùng mục tiêu:** nhà đầu tư cá nhân vốn lớn, môi giới cần tư vấn cách vào/ra lệnh, bộ phận quản trị rủi ro của quỹ nhỏ.

**Quyết định được hỗ trợ:**
- Lệnh cỡ này ở mã này có đáng làm không, chi phí dự kiến bao nhiêu.
- Nên thực hiện trong bao lâu và chia theo lịch nào (VWAP hay POV).
- Trong một rổ mã, mã nào rẻ nhất để giải ngân một khoản tiền cho trước.

## Tính năng

| Khối | Mô tả |
|---|---|
| **Ước lượng chi phí** | Chi phí theo bps và VND, gồm nửa spread cộng tác động thị trường (luật căn bậc hai). Phân loại quy mô lệnh theo tỷ lệ Q/ADV. |
| **Spread** | Ưu tiên spread thật đo từ sổ lệnh đã thu. Mã chưa có sổ lệnh được ước lượng từ nến 1 phút (bước giá, Abdi–Ranaldo) rồi cộng phần bù hiệu chỉnh theo nhóm thanh khoản. |
| **Ăn sổ lệnh (walk-the-book)** | Giá khớp bình quân và tỷ lệ khớp được nếu đặt toàn bộ lệnh ngay, dựa trên độ sâu đang hiển thị. |
| **Lịch chia lệnh** | Lịch VWAP theo hồ sơ khối lượng 15 phút, lịch POV theo trần tỷ lệ tham gia, kèm tỷ lệ tham gia cần thiết để xong trong khung giờ đã chọn. Trần tham gia được tính tối ưu theo đánh đổi giữa tác động giá và rủi ro giá chạy (mục tiêu *Cân bằng* hoặc *Cần xong nhanh*), hoặc người dùng tự đặt. |
| **Kết hợp dữ liệu realtime** | Giá khớp và sổ lệnh 3 mức giá cập nhật vài giây một lần qua WebSocket của SSI (không cần OTP). Nến 1 phút của phiên đang diễn ra lấy qua REST tới đúng thời điểm phân tích, so với các phiên đã thu để điều chỉnh giá, thanh khoản, biến động và spread. Ngoài giờ giao dịch dùng dữ liệu của phiên gần nhất. Lịch chia lệnh bắt đầu từ khung 15 phút hiện tại (hoặc phiên kế tiếp) và tự kéo sang các phiên sau (tối đa 5) khi không kịp. |
| **Thanh khoản trong ngày** | Bản đồ nhiệt spread theo khung 15 phút qua từng phiên. |
| **So sánh rổ mã** | Xếp hạng chi phí giao dịch cùng một giá trị cho toàn bộ 124 mã trong rổ. |
| **Kiểm chứng** | Sai số spread ước lượng so với spread thật, mô phỏng rải lệnh so với dồn lệnh (đối chiếu VWAP ngày và VWAP chính thức của SSI), hiệu chuẩn hệ số tác động *k* theo walk-forward. |

## Bắt đầu nhanh

Nếu máy đã có Python 3.11+ và Git, chừng này lệnh là đủ để mở sản phẩm với dữ liệu thật:

```bash
git clone https://github.com/waazei/pretrade-tca.git
cd pretrade-tca
python -m venv .venv                 # macOS: python3 -m venv .venv
.\.venv\Scripts\Activate.ps1         # macOS: source .venv/bin/activate
pip install -r requirements.txt
python scripts/load_snapshot.py
streamlit run src/app/streamlit_app.py
```

Không cần tài khoản chứng khoán hay API key vì toàn bộ dữ liệu đã được đóng gói sẵn. Với máy mới hoàn toàn, làm theo phần [Cài đặt](#cài-đặt) bên dưới.

## Cài đặt

### Yêu cầu

| Thành phần | Phiên bản | Ghi chú |
|---|---|---|
| Hệ điều hành | Windows 10/11 hoặc macOS 12 trở lên | Linux cũng chạy được với các lệnh giống macOS |
| Python | 3.11 trở lên | Đã kiểm thử trên 3.11, 3.13 và 3.14 |
| Git | bản bất kỳ | Dùng để tải mã nguồn |
| Dung lượng trống | khoảng 3 GB | Cho bộ dữ liệu sau khi giải nén và thư viện Python |
| Mạng | cần khi cài | Để tải thư viện và bộ dữ liệu; sau đó chạy offline được |

### Windows

Mở **PowerShell** (bấm phím Windows, gõ `PowerShell`, Enter) rồi chạy lần lượt từng khối lệnh.

**1. Cài Python và Git**

```powershell
winget install -e --id Python.Python.3.13
winget install -e --id Git.Git
```

Đóng PowerShell rồi mở lại để Windows nhận đường dẫn mới. Kiểm tra:

```powershell
py --version     # Python 3.13.x
git --version
```

> [!NOTE]
> Nếu máy không có `winget`, tải Python tại [python.org/downloads](https://www.python.org/downloads/) và **đánh dấu ô "Add python.exe to PATH"** ở màn hình đầu tiên của bộ cài. Git tải tại [git-scm.com](https://git-scm.com/download/win), giữ nguyên các lựa chọn mặc định.

**2. Tải mã nguồn**

```powershell
cd $HOME\Documents
git clone https://github.com/waazei/pretrade-tca.git
cd pretrade-tca
```

**3. Tạo môi trường ảo và cài thư viện**

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Sau khi kích hoạt, đầu dòng lệnh sẽ có tiền tố `(.venv)`. Mỗi lần mở PowerShell mới để làm việc với dự án, bạn cần vào lại thư mục dự án và chạy `.\.venv\Scripts\Activate.ps1`.

> [!TIP]
> Nếu PowerShell báo *"running scripts is disabled on this system"*, chạy lệnh sau một lần rồi kích hoạt lại:
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
> ```

**4. Tải bộ dữ liệu**

```powershell
python scripts\load_snapshot.py
```

**5. Mở sản phẩm**

```powershell
streamlit run src\app\streamlit_app.py
```

### macOS

Mở **Terminal** (Cmd + Space, gõ `Terminal`, Enter).

**1. Cài Python và Git**

Cách nhanh nhất là dùng [Homebrew](https://brew.sh). Nếu máy chưa có Homebrew, cài theo lệnh một dòng trên trang chủ của họ, sau đó:

```bash
brew install python@3.13 git
python3.13 --version   # Python 3.13.x
git --version
```

> [!NOTE]
> Không muốn dùng Homebrew thì tải bộ cài Python cho macOS tại [python.org/downloads](https://www.python.org/downloads/). Git được cài kèm Command Line Tools khi bạn chạy `xcode-select --install`.

**2. Tải mã nguồn**

```bash
cd ~
git clone https://github.com/waazei/pretrade-tca.git
cd pretrade-tca
```

**3. Tạo môi trường ảo và cài thư viện**

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Mỗi lần mở Terminal mới, vào lại thư mục dự án và chạy `source .venv/bin/activate`.

**4. Tải bộ dữ liệu**

```bash
python scripts/load_snapshot.py
```

**5. Mở sản phẩm**

```bash
streamlit run src/app/streamlit_app.py
```

### Về bước tải bộ dữ liệu

`load_snapshot.py` tải file `tca-vn-data.zip` (khoảng 0,5–0,6 GB) từ mục [Releases](https://github.com/waazei/pretrade-tca/releases) của dự án, kiểm tra tính toàn vẹn rồi đặt vào `storage/market.db`. Quá trình mất vài phút tùy tốc độ mạng. Khi xong, màn hình in ra số phiên và số dòng của từng bảng.

Nếu mạng chặn việc tải tự động, bạn có thể tải `tca-vn-data.zip` thủ công từ trang Releases bằng trình duyệt, rồi chỉ đường dẫn tới file đó:

```bash
python scripts/load_snapshot.py ~/Downloads/tca-vn-data.zip
```

## Sử dụng

Sau lệnh `streamlit run`, trình duyệt tự mở tại [http://localhost:8501](http://localhost:8501). Bấm `Ctrl + C` trong terminal khi muốn tắt.

### Màn hình chính

| Khu vực | Nội dung |
|---|---|
| **Thanh mã** (trên cùng) | Giá gần nhất tô màu theo tham chiếu, trần, sàn; khối lượng và giá trị giao dịch bình quân, biến động, spread của mã đang chọn. |
| **Phiếu lệnh** (cột trái) | Chọn chiều Mua/Bán, mã, giá trị lệnh (tỷ đồng), khung thời gian (tự động hoặc tự chọn giờ và số phiên) và mục tiêu thực hiện: *Cân bằng*, *Cần xong nhanh* (hệ thống tự tính tỷ lệ tham gia tối đa mỗi 15 phút) hoặc *Tự chọn %*. Đổi thông số không làm trang tính lại; bấm **Phân tích** để cập nhật kết quả. |
| **Chi phí dự kiến** (cột giữa) | Tổng chi phí theo bps và VND, phần chia giữa spread và tác động thị trường, hạng quy mô lệnh, khung thực thi gợi ý. Nút **Tính lại** tính lại theo giá mới nhất mà không cần đổi thông số. |
| **Sổ lệnh** (cột phải) | Trạng thái kết nối realtime, sổ lệnh 3 mức giá và kết quả nếu khớp toàn bộ lệnh ngay lập tức. Tiêu đề ghi rõ nguồn: *realtime lúc…* (trong phiên), *ảnh chụp realtime gần nhất lúc…* (ngoài giờ, lấy từ tệp đệm `storage/live_cache.db`) hoặc *ảnh chụp lịch sử lúc…* (mã chưa có ảnh chụp realtime, lấy từ bộ dữ liệu). |

### Các thẻ bên dưới

| Thẻ | Dùng để |
|---|---|
| **Lịch chia lệnh** | Xem khối lượng nên đặt trong từng khung 15 phút theo VWAP và POV, từ thời điểm phân tích tới hết cửa sổ, có thể trải trên nhiều phiên. Tầng dưới của biểu đồ cho biết mỗi lịch chiếm bao nhiêu % khối lượng thị trường so với trần tham gia. |
| **Thanh khoản trong ngày** | Tìm khung giờ spread hẹp nhất trên bản đồ nhiệt theo phiên. |
| **So sánh N mã** | Xếp hạng chi phí giao dịch cùng một giá trị trên toàn rổ. |
| **Kiểm chứng** | Xem sai số mô hình spread và kết quả mô phỏng rải lệnh so với dồn lệnh. |
| **Phương pháp** | Công thức, giả định và giới hạn của các con số trên màn hình, kèm biểu đồ đánh đổi tác động – rủi ro để chọn tỷ lệ tham gia cho lệnh đang xem. |

### Ví dụ

Muốn biết mua 20 tỷ đồng một mã vốn hóa trung bình tốn bao nhiêu: chọn **Mua**, chọn mã, nhập `20` vào ô *Giá trị lệnh (tỷ đồng)*, để mục tiêu *Cân bằng* rồi bấm **Phân tích**. Cột giữa cho biết chi phí ước tính và lệnh này bằng bao nhiêu phần trăm khối lượng giao dịch bình quân ngày. Mở thẻ **Lịch chia lệnh** để xem cách rải lệnh theo từng khung giờ, rồi sang **So sánh N mã** để xem cùng 20 tỷ đó thì mã nào trong rổ rẻ hơn.

### Dữ liệu realtime

Web luôn phân tích tại **thời điểm hiện tại** và luôn kết hợp dữ liệu của phiên đang diễn ra với các phiên đã thu. Mỗi lần phân tích, hệ thống lấy nến 1 phút của phiên hiện tại từ SSI (API dữ liệu thị trường, không cần OTP) tới đúng lúc đó; ngoài giờ giao dịch thì lấy phiên gần nhất. Sau đó so với các phiên đã thu:

- **Giá hiện tại** thay cho giá đóng cửa đã lưu; giá tham chiếu là giá đóng cửa phiên liền trước.
- **Thanh khoản hôm nay**: khối lượng đã khớp so với mức thường thấy tới cùng giờ, ví dụ `1,35×`. Khối lượng kỳ vọng của phần còn lại trong phiên và ADV dùng cho tác động thị trường được nhân với tỷ số này.
- **Biến động và spread hôm nay** so với bình thường, nhân vào σ ngày và spread nền.
- **Giá khớp và sổ lệnh** cập nhật vài giây một lần qua một kết nối WebSocket dùng chung (theo dõi tối đa 5 mã cùng lúc, vì máy chủ không cho phiên không OTP đăng ký cả rổ). Sổ lệnh mới nhất của mỗi mã được lưu vào `storage/live_cache.db` (không ghi vào `market.db`), để ngoài giờ giao dịch hoặc sau khi mở lại web vẫn hiện được ảnh chụp realtime gần nhất.
- **Cửa sổ thực thi**: mặc định tính từ khung 15 phút hiện tại tới hết phiên; nếu không đủ với giới hạn tham gia, hệ thống tự kéo sang phiên sau (tối đa 5 phiên). Ngoài giờ giao dịch, lịch bắt đầu từ phiên kế tiếp. Bật *Tự chọn khung thời gian* để đặt giờ bắt đầu, giờ kết thúc và số phiên.

Nhãn cạnh mã cổ phiếu cho biết nguồn dữ liệu đang dùng: **Realtime** (trong phiên), **Ngoài giờ giao dịch** (phiên gần nhất từ SSI), hoặc **Chưa kết nối SSI** (phiên gần nhất trong bộ dữ liệu đã tải). Lấy dữ liệu từ SSI cần `SSI_API_KEY` và `SSI_API_SECRET` trong `.env`; không có API key hoặc mất mạng thì web vẫn chạy với phiên gần nhất trong bộ dữ liệu và ghi rõ lý do. Các số liệu lịch sử luôn chỉ dùng những phiên **trước** phiên được phân tích.

### Tái lập kết quả kiểm chứng

Các con số trong thẻ *Kiểm chứng* và trong báo cáo có thể được tính lại từ đầu trên chính bộ dữ liệu vừa tải:

```bash
python scripts/calibrate.py
```

Script đo sai số spread ước lượng so với spread thật, hiệu chuẩn hệ số *k* theo walk-forward, mô phỏng rải lệnh so với dồn lệnh cho từng mã, rồi ghi kết quả vào `report/evidence/`. Vì dữ liệu giống hệt, kết quả sẽ trùng với các file đang có trong thư mục đó.

## Dữ liệu

### Bộ dữ liệu

Toàn bộ dữ liệu nằm trong một file SQLite: `storage/market.db`. Mọi dấu thời gian lưu theo giờ Việt Nam (Asia/Ho_Chi_Minh).

| Bảng | Nội dung | Nguồn |
|---|---|---|
| `quotes` | Sổ lệnh: các mức giá mua/bán tốt nhất và khối lượng (HOSE công bố 3 mức) | WebSocket |
| `trades` | Khớp lệnh: giá, khối lượng, bên chủ động | WebSocket |
| `bars_1m` | Nến 1 phút | REST |
| `daily` | Nến ngày và giá bình quân (VWAP) chính thức của SSI | REST |
| `spread_daily` | Spread theo mã, theo ngày: đo từ sổ lệnh thật và ước lượng từ nến | Tính từ các bảng trên |
| `collector_log` | Nhật ký bộ thu: khởi động, heartbeat, kết nối lại, lỗi | Bộ thu |

Rổ theo dõi gồm 124 mã (97 mã HOSE, 27 mã HNX): thành phần VN100 và HNX30 cộng thêm VHC, ANV, PVI, trải đủ các nhóm thanh khoản cao, trung bình và thấp. Danh sách được chốt trong [`data_sample/universe.json`](data_sample/universe.json). Giao diện và `calibrate.py` chỉ dùng đúng 124 mã này. DB còn chứa một phần dữ liệu của DGC và HAH: sáng 17/11 bộ thu chạy thử với rổ 49 mã, có hai mã này, tới 11:12 mới chuyển sang rổ 124 mã. Hai mã đó bị loại khỏi mọi kết quả.

### Nguồn gốc

Dữ liệu được thu từ **SSI FastConnect API v3** qua SDK chính thức [`ssi-sdk`](https://pypi.org/project/ssi-sdk/). Sổ lệnh và khớp lệnh được ghi trực tiếp từ luồng WebSocket trong giờ giao dịch, vì SSI không cung cấp sổ lệnh lịch sử. Nến 1 phút, nến ngày và VWAP chính thức được kéo qua REST sau mỗi phiên. Trước khi ghi, dữ liệu được chuẩn hóa định dạng thời gian và số, loại bản ghi thiếu trường bắt buộc hoặc giá không hợp lệ, khử trùng bằng mã băm nội dung tin, và đếm tin đến muộn hơn 30 giây vào nhật ký.

**Các phiên sổ lệnh.** DB có sổ lệnh của 12 phiên (04/11–23/11), tất cả được thu qua WebSocket của SSI FastConnect:

| Phiên | Số mã có sổ lệnh | Khớp lệnh |
|---|---|---|
| 04, 06, 09, 10, 11, 12, 13/11 | 97 mã HOSE | không có |
| 17/11 | 49 mã từ 09:29, 124 mã từ 11:12 | có |
| 18, 19, 20, 23/11 | 124 mã, cả phiên | có |

Nến 1 phút có 26 phiên (19/10–23/11), nến ngày 87 phiên (20/07–20/11).

Phiên 04/11 có 127 quote mang dấu giờ ngoài giờ giao dịch (01:11). Chúng nằm ngoài khớp lệnh liên tục nên đã bị loại khi tính spread.

Bộ dữ liệu phát hành là **bản sao nguyên vẹn** của cơ sở dữ liệu gốc, không lọc hay chỉnh sửa dòng nào. File kèm `manifest.json` ghi số dòng của từng bảng theo từng phiên và mã SHA-256. `load_snapshot.py` đối chiếu cả hai trước khi nhập, nên dữ liệu trên máy bạn trùng khớp với dữ liệu dùng trong báo cáo.

Lược đồ cột và quy tắc làm sạch chi tiết ở [`docs/data.md`](docs/data.md). Quy trình thu dữ liệu và đóng gói bộ dữ liệu được mô tả trong [`docs/operations.md`](docs/operations.md). Thư mục [`data_sample/`](data_sample/) có sẵn vài trăm dòng mẫu của từng bảng để xem nhanh mà không cần tải bộ dữ liệu.

## Kiến trúc

```mermaid
flowchart LR
    subgraph SSI["SSI FastConnect v3"]
        REST["REST<br/>nến 1 phút, nến ngày, VWAP"]
        WS["WebSocket<br/>sổ lệnh + khớp lệnh"]
    end
    REST --> H["data.historical"]
    WS --> C["data.collector"]
    H --> CL["data.cleaning<br/>chuẩn hóa, khử trùng"]
    C --> CL
    CL --> DB[("SQLite<br/>storage/market.db")]
    DB --> F["finance<br/>spread, impact, lịch chia lệnh"]
    F --> A["analytics<br/>hiệu chuẩn, kiểm chứng, xếp hạng"]
    A --> UI["Streamlit<br/>giao diện người dùng"]
```

Lớp `finance` chỉ gồm các hàm thuần, không đọc ghi dữ liệu, nên có thể kiểm thử độc lập. Chi tiết từng thành phần nằm ở [`docs/architecture.md`](docs/architecture.md).

## Cấu trúc thư mục

```
pretrade-tca/
├── src/
│   ├── ssi_api/        # cấu hình, đăng nhập, REST và WebSocket của SSI
│   ├── data/           # lược đồ, làm sạch, lưu trữ SQLite, bộ thu, kéo lịch sử, snapshot
│   ├── finance/        # spread, ước lượng spread, sổ lệnh, tác động, hồ sơ khối lượng, lịch, mô phỏng
│   ├── analytics/      # chỉ số, mô hình spread, hiệu chuẩn, kiểm chứng, xếp hạng
│   └── app/            # giao diện Streamlit
├── scripts/
│   ├── load_snapshot.py    # tải và nhập bộ dữ liệu
│   ├── calibrate.py        # tính lại kết quả kiểm chứng
│   └── ...                 # các script thu dữ liệu, xem docs/operations.md
├── tests/              # 106 kiểm thử tự động
├── data_sample/        # rổ mã đã chốt và mẫu dữ liệu
├── docs/               # kiến trúc, dữ liệu, phương pháp, vận hành
├── report/             # bằng chứng kiểm chứng (evidence/), tạo bởi scripts/calibrate.py
├── .streamlit/         # cấu hình giao diện
└── requirements.txt
```

Thư mục `storage/` được tạo khi tải bộ dữ liệu và không nằm trên GitHub.

## Phương pháp

Trình bày đầy đủ, kèm lý do lựa chọn và giả định, ở [`docs/methodology.md`](docs/methodology.md).

**Spread.** Spread tương đối = (Ask₁ − Bid₁) / Mid × 10⁴ (bps). Nửa spread là chi phí tối thiểu khi lấy thanh khoản bằng lệnh thị trường.

**Spread ước lượng.** Với mã hoặc phiên chưa có sổ lệnh, spread được ước lượng từ nến 1 phút bằng max(1 bước giá, Abdi & Ranaldo 2017), rồi **cộng** phần bù median(thật − ước lượng) của nhóm thanh khoản, không thấp hơn 1 bước giá. Phép cộng được chọn vì khoảng 90% ước lượng đúng bằng 1 bước giá, còn spread thật là 1 bước giá cộng thêm một phần vượt. Kiểm định ngoài mẫu theo ngày cho thấy hệ số nhân median(thật/ước lượng) dùng trước đây làm sai số tăng, còn phần bù cộng làm sai số giảm (`report/evidence/spread_oos.csv`). Ước lượng Corwin & Schultz (2012) được tính để đối chiếu.

**Tác động thị trường.** Theo luật căn bậc hai (Almgren và cộng sự, 2005):

$$\text{Impact (bps)} = k \cdot \sigma_{\text{ngày}} \cdot \sqrt{Q / \text{ADV}} \times 10^4$$

với *k* mặc định 0,6 (vùng 0,3–1,0 trong tài liệu). Có thể bật *k hiệu chuẩn*, nhưng đây là **proxy**: hồi quy |lợi suất khung 15 phút| theo σ·√(khối lượng khung / ADV) của *toàn thị trường*. Dự án không có lệnh mẹ và chuỗi khớp lệnh thật của nhà đầu tư, nên *k* này đo quan hệ biến động–khối lượng chứ không đo tác động của một lệnh cụ thể; ngoài mẫu nó cũng không dự báo tốt hơn *k* = 0,6. Để so sánh: nếu giá chỉ đi ngẫu nhiên với phương sai tỷ lệ theo khối lượng, hoàn toàn không có tác động lệnh, hồi quy vẫn cho *k* ≈ √(2/π) ≈ 0,80. Mức *k* hiệu chuẩn được (≈ 0,68) vì vậy không phải bằng chứng đã đo được tác động thị trường; nó chỉ dùng để so sánh tương đối giữa các mã. Kyle λ (1985) trên nến 1 phút và Amihud (2002) trên nến ngày được dùng làm thước đo thanh khoản bổ sung.

**Tổng chi phí** = nửa spread + tác động thị trường, quy đổi sang VND theo giá trị lệnh.

**Lịch chia lệnh.** Khối lượng lệnh được làm tròn về lô 100 một lần và dùng chung cho mọi phép tính. Hồ sơ khối lượng là trung vị tỷ trọng khối lượng theo khung 15 phút qua các phiên. Lịch VWAP phân bổ lệnh theo hồ sơ này, chia lô theo phương pháp phần dư lớn nhất nên mọi lệnh con là bội số 100. VWAP không có trần tham gia; giao diện cảnh báo khi một khung vượt trần đã chọn. Lịch POV giới hạn khối lượng mỗi khung theo trần tỷ lệ tham gia và báo phần chưa thể hoàn tất.

**Tỷ lệ tham gia tối ưu.** Mua với tỷ lệ tham gia ρ (lệnh / khối lượng thị trường) thì mất q/ρ phiên, với q = Q/ADV. Tác động là k·σ·√ρ (trùng công thức trên khi thực hiện trong một phiên); rủi ro giá trôi khi còn giữ phần lệnh chưa khớp là σ·√(q/(3ρ)) (Almgren & Chriss, 2000). Cực tiểu tác động + λ × rủi ro cho nghiệm đóng ρ* = λ·√(q/3)/k, chặn trong 5–50%. Mục tiêu *Cân bằng* dùng λ = 1, *Cần xong nhanh* dùng λ = 2. λ là khẩu vị rủi ro của người đặt lệnh và *k* là giả định, nên ρ* là mức tối ưu theo mô hình chứ không phải con số đo được. Với lệnh rất lớn so với ADV, ρ* chạm trần 50%; khi đó nên cân nhắc giao dịch thỏa thuận.

**Kết hợp dữ liệu realtime.** Ba tỷ số hôm nay/bình thường, tính từ nến 1 phút của phiên đang phân tích tới thời điểm phân tích và các phiên trước đó: khối lượng đã khớp so với ADV × tỷ trọng khối lượng thường thấy tới cùng giờ; độ lệch chuẩn lợi suất 1 phút so với trung vị các phiên trước; spread ước lượng từ nến so với trung vị các phiên trước. Đầu phiên dữ liệu còn ít nên mỗi tỷ số được co về 1 theo dạng tỷ số^w, với w tăng tuyến tính tới 1 khi đã qua 30% khối lượng thường thấy của phiên (khối lượng), 120 lợi suất 1 phút (biến động) hoặc 60 nến khớp lệnh liên tục (spread); tỷ số cũng được giới hạn trong khoảng hợp lý. Công thức chi phí giữ nguyên, chỉ thay đầu vào: giá hiện tại, ADV × tỷ số khối lượng, σ × tỷ số biến động, spread nền × tỷ số spread. Lịch nhiều phiên dùng khối lượng kỳ vọng đã điều chỉnh cho phần còn lại của phiên đang diễn ra và bình quân lịch sử cho các phiên sau.

**Ngưỡng quy mô** theo Q/ADV: dưới 1%, 1–5%, 5–20% và trên 20% (Kissell 2013), dùng để gợi ý khung thời gian thực thi.

**Kiểm chứng.** (1) Spread: sai số của ước lượng thô trong mẫu, và sai số ngoài mẫu theo ngày của spread sau hiệu chỉnh. (2) *k*: tách tập theo thời gian, đo sai số ngoài mẫu. (3) Lịch chia lệnh: mô phỏng rải theo lịch VWAP và dồn toàn bộ lệnh vào đầu phiên, đo độ lệch so với VWAP ngày (tracking error) và tỷ lệ khớp. Mô phỏng giả định khớp tại VWAP từng khung và không có phản ứng giá do chính lệnh. Vì vậy kết quả cho biết lịch bám benchmark tốt đến đâu, **không phải số bps tiết kiệm được khi giao dịch thật**. Ở các mã thanh khoản mỏng, lịch rải còn khớp được ít hơn dồn lệnh.

## Kiểm thử

```bash
pytest -q
```

Kết quả mong đợi: `124 passed`. Bộ kiểm thử bao phủ các hàm tài chính (spread, ước lượng spread, ăn sổ lệnh, tác động, hồ sơ khối lượng, lịch, mô phỏng), quy tắc làm sạch và lưu trữ dữ liệu, việc đóng gói và kiểm chứng bộ dữ liệu, các cơ chế an toàn của bộ thu (dừng đúng giờ, giữ dữ liệu khi ghi DB lỗi, dừng gọn khi luồng realtime hỏng), cùng chế độ realtime (không dùng nến sau thời điểm phân tích, chỉ dùng lịch sử trước phiên, co tỷ số đầu phiên, lịch nhiều phiên), tỷ lệ tham gia tối ưu (nghiệm đóng trùng cực tiểu tìm bằng lưới) và nguồn realtime (giữ bản mới nhất mỗi mã, giới hạn 5 mã, tự kết nối lại, giữ ảnh chụp sổ lệnh qua lần khởi động lại). Bộ kiểm thử dùng dữ liệu tổng hợp, không gọi mạng và không cần tải bộ dữ liệu.

## Xử lý sự cố

<details>
<summary><b>Windows mở Microsoft Store khi gõ <code>python</code></b></summary>

Python chưa được cài, hoặc Windows đang dùng lối tắt của Store. Cài Python theo [bước 1](#windows), sau đó dùng `py` thay cho `python` khi tạo môi trường ảo. Có thể tắt lối tắt ở *Settings → Apps → Advanced app settings → App execution aliases*.
</details>

<details>
<summary><b><code>zsh: command not found: python</code> trên macOS</b></summary>

macOS không có lệnh `python` ngoài môi trường ảo. Dùng `python3.13` (hoặc `python3`) khi tạo `.venv`. Sau khi `source .venv/bin/activate`, lệnh `python` sẽ dùng được.
</details>

<details>
<summary><b><code>ModuleNotFoundError</code> khi chạy script</b></summary>

Môi trường ảo chưa được kích hoạt. Kiểm tra đầu dòng lệnh có `(.venv)` chưa; nếu chưa thì vào thư mục dự án, kích hoạt lại rồi chạy lại lệnh.
</details>

<details>
<summary><b>Lỗi SSL hoặc <code>CERTIFICATE_VERIFY_FAILED</code> khi tải bộ dữ liệu trên macOS</b></summary>

Python cài từ python.org trên macOS chưa có sẵn chứng chỉ. Mở *Applications → Python 3.x* và chạy **Install Certificates.command**, sau đó chạy lại `load_snapshot.py`. Cách khác là tải file thủ công như hướng dẫn ở mục [Về bước tải bộ dữ liệu](#về-bước-tải-bộ-dữ-liệu).
</details>

<details>
<summary><b>Báo "SHA-256 không khớp" hoặc "Số dòng không khớp"</b></summary>

File tải về bị hỏng hoặc chưa tải trọn. Chạy lại `python scripts/load_snapshot.py`. Dữ liệu trên máy không bị ảnh hưởng, vì DB chỉ được đặt vào chỗ sau khi kiểm tra thành công.
</details>

<details>
<summary><b>Báo "storage/market.db đã có dữ liệu"</b></summary>

Máy đã có bộ dữ liệu từ lần trước. Muốn thay bằng bản mới, chạy `python scripts/load_snapshot.py --force`. DB cũ được đổi tên thành `market.backup-<thời gian>.db` thay vì bị xóa.
</details>

<details>
<summary><b>Giao diện báo "Chưa có dữ liệu"</b></summary>

Bước tải bộ dữ liệu chưa chạy hoặc chưa thành công. Chạy `python scripts/load_snapshot.py` và đợi tới dòng *"Đã nhập dữ liệu vào storage/market.db"*.
</details>

<details>
<summary><b>Cổng 8501 đang bị chiếm</b></summary>

Chạy giao diện ở cổng khác: `streamlit run src/app/streamlit_app.py --server.port 8502`.
</details>

## Giới hạn đã biết

- HOSE chỉ công bố 3 mức giá tốt nhất, nên mô hình chỉ đo được thanh khoản **nhìn thấy**. Lệnh ẩn, giao dịch thỏa thuận và lô lẻ nằm ngoài phạm vi.
- Sổ lệnh lịch sử không có sẵn qua API, chỉ thu được theo thời gian thực. Số phiên sổ lệnh vì vậy giới hạn ở những ngày đã tự thu.
- Bộ dữ liệu phát hành là ảnh chụp tại một thời điểm. Chế độ realtime bổ sung giá, sổ lệnh và nến 1 phút của phiên đang diễn ra nhưng không ghi vào bộ dữ liệu. ADV, σ và hồ sơ khối lượng vẫn lấy từ các phiên đã lưu, nên càng xa phiên cuối của bộ dữ liệu thì càng nên chạy `python scripts/fetch_history.py` (không cần OTP) để cập nhật.
- Spread ước lượng từ nến có sai số, lớn nhất ở nhóm thanh khoản thấp. Sai số trong mẫu ở `report/evidence/spread_accuracy.csv`, ngoài mẫu sau hiệu chỉnh ở `report/evidence/spread_oos.csv`.
- Hệ số *k* hiệu chuẩn là proxy từ khối lượng toàn thị trường theo khung thời gian, không phải tác động đo từ lệnh của một nhà đầu tư cụ thể. Nó không chứng minh được đã đo tác động thị trường thực.
- Mô phỏng chia lệnh dùng dữ liệu quá khứ và không tính đến phản ứng của thị trường với chính lệnh của người dùng. Nó đo độ bám VWAP, không đo chi phí tiết kiệm được.
- Sổ lệnh realtime chỉ có cho tối đa 5 mã đang xem cùng lúc. Mã chưa được mở trên web trong giờ giao dịch chỉ có ảnh chụp lịch sử từ bộ dữ liệu; tiêu đề ô sổ lệnh luôn ghi rõ thời điểm và nguồn. SSI không cung cấp sổ lệnh ngoài giờ, nên ảnh chụp realtime chỉ có từ lúc web được mở trong phiên.
- Trần/sàn hiển thị được suy từ giá đóng cửa phiên trước và biên độ thường (±7% HOSE, ±10% HNX). Ngày đầu niêm yết, ngày giao dịch không hưởng quyền hoặc biên độ đặc biệt có thể hiển thị sai; giá trị này chỉ dùng để tô màu bảng giá.

Mọi con số do công cụ đưa ra là **ước lượng có sai số**, không phải cam kết về chi phí thực tế.

## Tài liệu tham khảo

- Abdi, F., & Ranaldo, A. (2017). A simple estimation of bid-ask spreads from daily close, high, and low prices. *Review of Financial Studies*, 30(12), 4437–4480.
- Almgren, R., & Chriss, N. (2000). Optimal execution of portfolio transactions. *Journal of Risk*, 3(2), 5–39.
- Almgren, R., Thum, C., Hauptmann, E., & Li, H. (2005). Direct estimation of equity market impact. *Risk*, 18(7), 58–62.
- Amihud, Y. (2002). Illiquidity and stock returns: Cross-section and time-series effects. *Journal of Financial Markets*, 5(1), 31–56.
- Bouchaud, J.-P., Bonart, J., Donier, J., & Gould, M. (2018). *Trades, Quotes and Prices: Financial Markets Under the Microscope*. Cambridge University Press.
- Corwin, S. A., & Schultz, P. (2012). A simple way to estimate bid-ask spreads from daily high and low prices. *Journal of Finance*, 67(2), 719–760.
- Kissell, R. (2013). *The Science of Algorithmic Trading and Portfolio Management*. Academic Press.
- Kyle, A. S. (1985). Continuous auctions and insider trading. *Econometrica*, 53(6), 1315–1335.
- SSI Developer Portal: <https://developers.ssi.com.vn>
- SSI Python SDK: <https://pypi.org/project/ssi-sdk/>

---

<div align="center">
<sub>Đồ án cá nhân cuối kỳ môn <b>Gói phần mềm ứng dụng cho tài chính 1</b>, Trường Đại học Kinh tế – Luật, ĐHQG-HCM.</sub>
</div>
