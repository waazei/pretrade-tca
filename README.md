<div align="center">

# TCA-VN

**Ước lượng chi phí thực thi và lập lịch chia lệnh cho lệnh lớn trên thị trường chứng khoán Việt Nam**

[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.49%2B-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io)
[![SSI FastConnect](https://img.shields.io/badge/D%E1%BB%AF%20li%E1%BB%87u-SSI%20FastConnect%20v3-1E5BB8)](https://developers.ssi.com.vn)
[![Tests](https://img.shields.io/badge/tests-81%20passed-0E9F6E)](#kiểm-thử)
[![Platform](https://img.shields.io/badge/n%E1%BB%81n%20t%E1%BA%A3ng-Windows%20%7C%20macOS-5E6B75)](#cài-đặt)

[Giới thiệu](#giới-thiệu) ·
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
- [Kiến trúc](#kiến-trúc)
- [Cài đặt](#cài-đặt)
- [Cấu hình SSI FastConnect](#cấu-hình-ssi-fastconnect)
- [Sử dụng](#sử-dụng)
- [Chạy tự động hằng ngày](#chạy-tự-động-hằng-ngày)
- [Dữ liệu và lưu trữ](#dữ-liệu-và-lưu-trữ)
- [Cấu trúc thư mục](#cấu-trúc-thư-mục)
- [Phương pháp](#phương-pháp)
- [Kiểm thử](#kiểm-thử)
- [Xử lý sự cố](#xử-lý-sự-cố)
- [Giới hạn đã biết](#giới-hạn-đã-biết)
- [Tài liệu tham khảo](#tài-liệu-tham-khảo)

## Giới thiệu

Khi một nhà đầu tư mua hoặc bán khối lượng lớn, chính lệnh của họ sẽ đẩy giá đi ngược lợi ích của mình. Với các mã thanh khoản trung bình và thấp trên HOSE, HNX, khoản trượt giá này thường lớn hơn cả phí giao dịch. Một số công ty chứng khoán đã có lệnh thuật toán (TWAP, Iceberg), nhưng các công cụ đó chỉ *thực hiện* lệnh. Chúng không trả lời câu hỏi cần có **trước khi** đặt lệnh:

> *Mua 20 tỷ đồng mã X thì tốn khoảng bao nhiêu điểm cơ bản (bps), và nên rải lệnh trong phiên như thế nào?*

TCA-VN (Transaction Cost Analysis) trả lời câu hỏi đó bằng dữ liệu sổ lệnh và khớp lệnh tự thu từ SSI FastConnect, kết hợp với các mô hình chi phí thực thi phổ biến trong tài liệu vi cấu trúc thị trường.

**Người dùng mục tiêu:** nhà đầu tư cá nhân vốn lớn, môi giới cần tư vấn cách vào/ra lệnh, bộ phận quản trị rủi ro của quỹ nhỏ.

**Quyết định được hỗ trợ:**
- Lệnh cỡ này ở mã này có đáng làm không, chi phí dự kiến bao nhiêu.
- Nên thực hiện trong bao lâu và chia theo lịch nào (VWAP hay POV).
- Trong một rổ mã, mã nào rẻ nhất để giải ngân một khoản tiền cho trước.

## Tính năng

| Khối | Mô tả |
|---|---|
| **Ước lượng chi phí** | Chi phí theo bps và VND, gồm nửa spread cộng tác động thị trường (luật căn bậc hai). Phân loại quy mô lệnh theo tỷ lệ Q/ADV. |
| **Spread** | Ưu tiên spread thật đo từ sổ lệnh đã thu. Mã chưa có sổ lệnh được ước lượng từ nến 1 phút (bước giá, Abdi–Ranaldo) rồi nhân hệ số hiệu chỉnh theo nhóm thanh khoản. |
| **Ăn sổ lệnh (walk-the-book)** | Giá khớp bình quân và tỷ lệ khớp được nếu đặt toàn bộ lệnh ngay, dựa trên độ sâu đang hiển thị. |
| **Lịch chia lệnh** | Lịch VWAP theo hồ sơ khối lượng 15 phút, lịch POV theo trần tỷ lệ tham gia, kèm tỷ lệ tham gia cần thiết để xong trong khung giờ đã chọn. |
| **Thanh khoản trong ngày** | Bản đồ nhiệt spread theo khung 15 phút qua từng phiên. |
| **So sánh rổ mã** | Xếp hạng chi phí giao dịch cùng một giá trị cho toàn bộ mã trong rổ. |
| **Kiểm chứng** | Sai số spread ước lượng so với spread thật, mô phỏng rải lệnh so với dồn lệnh (đối chiếu VWAP ngày và VWAP chính thức của SSI), hiệu chuẩn hệ số tác động *k* theo walk-forward. |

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

## Cài đặt

### Yêu cầu

| Thành phần | Phiên bản | Ghi chú |
|---|---|---|
| Hệ điều hành | Windows 10/11 hoặc macOS 12 trở lên | Linux cũng chạy được với các lệnh giống macOS |
| Python | 3.11 trở lên | Đã kiểm thử trên 3.11, 3.13 và 3.14 |
| Git | bản bất kỳ | Dùng để tải mã nguồn |
| Tài khoản SSI | có đăng ký FastConnect API | Chỉ cần khi thu dữ liệu, xem [Cấu hình SSI FastConnect](#cấu-hình-ssi-fastconnect) |

Các bước dưới đây giả định máy hoàn toàn mới. Nếu máy đã có Python 3.11+ và Git, bạn có thể bắt đầu từ bước 2.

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

Sau khi kích hoạt, đầu dòng lệnh sẽ có tiền tố `(.venv)`. Mỗi lần mở terminal mới để làm việc với dự án, bạn cần chạy lại `.\.venv\Scripts\Activate.ps1`.

> [!TIP]
> Nếu PowerShell báo *"running scripts is disabled on this system"*, chạy lệnh sau một lần rồi kích hoạt lại:
> ```powershell
> Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
> ```

**4. Kiểm tra cài đặt**

```powershell
pytest -q
```

Kết quả mong đợi: `81 passed`. Bộ kiểm thử không cần mạng và không cần tài khoản SSI.

### macOS

Mở **Terminal** (Cmd + Space, gõ `Terminal`, Enter).

**1. Cài Python và Git**

Cách nhanh nhất là dùng [Homebrew](https://brew.sh). Nếu máy chưa có Homebrew, cài theo hướng dẫn một dòng lệnh trên trang chủ của họ, sau đó:

```bash
brew install python@3.13 git
python3.13 --version   # Python 3.13.x
git --version
```

> [!NOTE]
> Không muốn dùng Homebrew thì tải bộ cài Python cho macOS tại [python.org/downloads](https://www.python.org/downloads/). Git sẽ được cài kèm Command Line Tools khi bạn chạy `xcode-select --install`.

**2. Tải mã nguồn**

```bash
cd ~
git clone https://github.com/waazei/pretrade-tca.git
cd pretrade-tca
```

> [!WARNING]
> Nên để dự án ngay trong thư mục người dùng (`~/pretrade-tca`) thay vì Desktop, Documents hay Downloads. macOS giới hạn quyền truy cập các thư mục đó, khiến lịch chạy tự động bằng `cron` không đọc được dự án.

**3. Tạo môi trường ảo và cài thư viện**

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Mỗi lần mở Terminal mới, chạy lại `source .venv/bin/activate` trong thư mục dự án.

**4. Kiểm tra cài đặt**

```bash
pytest -q
```

Kết quả mong đợi: `81 passed`.

## Cấu hình SSI FastConnect

Dữ liệu thị trường lấy từ **SSI FastConnect API v3** thông qua SDK chính thức [`ssi-sdk`](https://pypi.org/project/ssi-sdk/). Bạn cần một tài khoản chứng khoán SSI đã đăng ký dịch vụ FastConnect.

**1. Tạo API key**

Đăng nhập [developers.ssi.com.vn](https://developers.ssi.com.vn), vào mục **Quản lý API Key** và tạo một cặp **API Key** và **API Secret**. Dự án chỉ đọc dữ liệu thị trường nên **không cần Private Key** (khóa này chỉ dùng để đặt lệnh).

**2. Tạo file `.env`**

| Windows | macOS |
|---|---|
| `Copy-Item .env.example .env`<br>`notepad .env` | `cp .env.example .env`<br>`open -e .env` |

Điền hai giá trị vừa tạo:

```ini
SSI_API_KEY=khoa_cua_ban
SSI_API_SECRET=bi_mat_cua_ban
SYMBOLS=VN100,HNX30,VHC,ANV,PVI
```

`SYMBOLS` nhận mã lẻ và tên rổ chỉ số (`VN30`, `VN100`, `HNX30`…), phân cách bằng dấu phẩy. Rổ mặc định gồm 124 mã (97 mã HOSE, 27 mã HNX), trải đủ các nhóm thanh khoản cao, trung bình và thấp. Lần chạy đầu, chương trình tra thành phần rổ từ SSI, loại mã không còn giao dịch rồi **chốt** danh sách vào `data_sample/universe.json`. Các lần sau dùng lại đúng danh sách này để dữ liệu giữa các phiên nhất quán. Muốn lấy lại thành phần rổ, đổi `SYMBOLS` hoặc chạy `python scripts/fetch_history.py --refresh-universe`.

> [!CAUTION]
> `.env` và `storage/token.json` chứa thông tin đăng nhập. Cả hai đã được `.gitignore` chặn, đừng chia sẻ hay đưa chúng lên GitHub dưới bất kỳ hình thức nào.

**3. Kiểm tra kết nối**

```bash
python scripts/check_connection.py
```

Script đăng nhập (không cần OTP), in rổ mã đã chốt và vài nến mẫu của mã đầu tiên. Nếu thấy các dòng `Đăng nhập : OK` và `Rổ mã : 124 mã`, cấu hình đã đúng.

## Sử dụng

Mọi lệnh dưới đây chạy trong thư mục dự án, với môi trường ảo đã kích hoạt. Trên Windows, đường dẫn có thể viết `scripts\run_daily.py` hoặc `scripts/run_daily.py` đều được.

### Quy trình đề xuất

| Bước | Lệnh | Khi nào chạy |
|---|---|---|
| 1. Kéo dữ liệu lịch sử | `python scripts/fetch_history.py` | Một lần sau khi cấu hình xong |
| 2. Thu dữ liệu realtime | `python scripts/run_daily.py` | Mỗi ngày giao dịch, trước 9:00 |
| 3. Mở giao diện | `streamlit run src/app/streamlit_app.py` | Bất cứ lúc nào |
| 4. Hiệu chuẩn và kiểm chứng | `python scripts/calibrate.py` | Khi đã thu được vài phiên |

**1. Kéo dữ liệu lịch sử**

```bash
python scripts/fetch_history.py
```

Tải nến 1 phút 30 ngày gần nhất, nến ngày 120 ngày và VWAP chính thức cho toàn bộ rổ mã. Bước này chỉ dùng REST nên không cần OTP. Lần đầu với rổ 124 mã có thể mất vài chục phút. Nếu bị ngắt giữa chừng, chạy lại với `--only-missing` để chỉ tải các mã còn thiếu.

**2. Thu sổ lệnh và khớp lệnh trong phiên**

```bash
python scripts/run_daily.py
```

Script làm trọn một ngày:

1. Đăng nhập có OTP. Khi cửa sổ lệnh báo, mở app **SSI iBoard** trên điện thoại và **duyệt yêu cầu đăng nhập** (Smart OTP). Tài khoản dùng OTP qua SMS thì gõ mã vào cửa sổ lệnh.
2. Nhận sổ lệnh và khớp lệnh của toàn rổ qua WebSocket, ghi vào SQLite theo lô mỗi 2 giây. Mất kết nối sẽ tự kết nối lại.
3. Đúng 15:05, tự dừng thu, bổ sung nến lịch sử của ngày, tính spread theo ngày và xuất mẫu dữ liệu vào `data_sample/`.

Nên khởi động trước 9:00 để kịp duyệt OTP trước giờ mở cửa. Chạy sau 15:05 thì script bỏ qua phần realtime và chỉ làm bước 3. Nhật ký mỗi ngày nằm ở `logs/run_daily_YYYYMMDD.log`.

> [!WARNING]
> SSI chỉ cho **một phiên đăng nhập trên mỗi API key**. Trong lúc `run_daily.py` đang thu (9:00–15:05), đừng chạy thêm `fetch_history.py`, `check_connection.py` hay một bản `run_daily.py` thứ hai, vì phiên mới có thể làm phiên đang thu bị đăng xuất.

**3. Mở giao diện**

```bash
streamlit run src/app/streamlit_app.py
```

Trình duyệt tự mở tại [http://localhost:8501](http://localhost:8501). Giao diện chỉ đọc `storage/market.db`, không đăng nhập SSI, nên có thể mở song song khi bộ thu đang chạy. Bấm `Ctrl + C` trong terminal để tắt.

Màn hình chính gồm ba cột: **phiếu lệnh** (chọn mã, chiều mua/bán, giá trị, khung thời gian, trần POV), **chi phí dự kiến** (bps, VND, hạng quy mô, khung thực thi gợi ý) và **sổ lệnh** gần nhất. Bên dưới là các thẻ *Lịch chia lệnh*, *Thanh khoản trong ngày*, *So sánh N mã*, *Kiểm chứng* và *Phương pháp*.

**4. Hiệu chuẩn và kiểm chứng**

```bash
python scripts/calibrate.py
```

Đo sai số spread ước lượng so với spread thật, hiệu chuẩn hệ số *k* theo walk-forward và mô phỏng rải lệnh so với dồn lệnh trên từng mã. Kết quả in ra màn hình và lưu vào `report/evidence/`. Hệ số hiệu chỉnh spread được ghi vào `storage/spread_calibration.json` và giao diện tự dùng ở lần mở sau.

### Đăng nhập và OTP

Streaming của SSI v3 yêu cầu OTP. Sau lần duyệt đầu tiên trong ngày, phiên được lưu ở `storage/token.json` và tự gia hạn bằng refresh token. Vì vậy các script chạy sau đó trong ngày (kể cả bước kéo lịch sử lúc 15:05) không cần OTP nữa. Hạn của access token và refresh token được in ra mỗi lần đăng nhập. Khi refresh token hết hạn, lần chạy kế tiếp sẽ yêu cầu duyệt OTP lại.

## Chạy tự động hằng ngày

### Windows: Task Scheduler

```powershell
powershell -ExecutionPolicy Bypass -File scripts\schedule_windows.ps1
```

Lệnh đăng ký tác vụ `TCA-VN daily` chạy `run_daily.py` lúc 08:40 từ thứ Hai đến thứ Sáu. Tác vụ chạy trong cửa sổ lệnh hiển thị để bạn theo dõi (và nhập OTP nếu dùng SMS), tự đánh thức máy khỏi chế độ ngủ và chạy bù ngay khi có thể nếu bị lỡ giờ. Script yêu cầu môi trường ảo nằm đúng ở `.venv` trong thư mục dự án.

| Việc cần làm | Lệnh |
|---|---|
| Đổi giờ chạy | `powershell -ExecutionPolicy Bypass -File scripts\schedule_windows.ps1 -At 8:30AM` |
| Chạy ngay | `Start-ScheduledTask -TaskName "TCA-VN daily"` |
| Tạm dừng | `Disable-ScheduledTask -TaskName "TCA-VN daily"` |
| Bật lại | `Enable-ScheduledTask -TaskName "TCA-VN daily"` |
| Gỡ bỏ | `Unregister-ScheduledTask -TaskName "TCA-VN daily" -Confirm:$false` |

> [!NOTE]
> Tác vụ chỉ chạy khi máy đang bật. Nếu bạn tắt hẳn máy qua đêm, hãy mở máy và đăng nhập Windows trước 08:40, hoặc dùng lệnh *Chạy ngay* ở bảng trên.

### macOS: cron

Mở bảng lịch bằng `crontab -e` và thêm một dòng (thay đường dẫn bằng thư mục dự án của bạn):

```cron
40 8 * * 1-5 cd "$HOME/pretrade-tca" && mkdir -p logs && .venv/bin/python scripts/run_daily.py >> logs/cron.log 2>&1
```

Một số lưu ý trên macOS:

- `cron` dùng giờ của máy. Nếu máy không đặt múi giờ Việt Nam (UTC+7), hãy quy đổi `40 8` cho đúng 08:40 giờ Việt Nam. Giờ dừng 15:05 trong script luôn tính theo giờ Việt Nam.
- Mac phải thức lúc 08:40. Có thể hẹn giờ đánh thức máy bằng `sudo pmset repeat wakeorpoweron MTWRF 08:35:00`.
- Lịch này chạy ngầm, không có cửa sổ để gõ mã. Vì vậy cần dùng Smart OTP (duyệt trên app iBoard), không dùng được OTP qua SMS.

## Dữ liệu và lưu trữ

Toàn bộ dữ liệu nằm trong một file SQLite ở chế độ WAL: `storage/market.db`. Mọi dấu thời gian lưu theo giờ Việt Nam (Asia/Ho_Chi_Minh).

| Bảng | Nội dung | Nguồn |
|---|---|---|
| `quotes` | Sổ lệnh: các mức giá mua/bán tốt nhất và khối lượng (HOSE công bố 3 mức) | WebSocket |
| `trades` | Khớp lệnh: giá, khối lượng, bên chủ động | WebSocket |
| `bars_1m` | Nến 1 phút | REST |
| `daily` | Nến ngày và giá bình quân (VWAP) chính thức của SSI | REST |
| `spread_daily` | Spread theo mã, theo ngày: đo từ sổ lệnh thật và ước lượng từ nến | Tính từ các bảng trên |
| `collector_log` | Nhật ký bộ thu: khởi động, heartbeat, kết nối lại, lỗi | Bộ thu |

Dữ liệu được làm sạch trước khi ghi: chuẩn hóa định dạng thời gian và số, loại bản ghi thiếu trường bắt buộc hoặc giá không hợp lệ, khử trùng bằng mã băm nội dung tin, đếm tin đến muộn hơn 30 giây và ghi vào nhật ký. Lược đồ cột và quy tắc làm sạch chi tiết ở [`docs/data.md`](docs/data.md).

`storage/` và `logs/` không được đưa lên git vì dung lượng lớn và có chứa phiên đăng nhập. Để người đọc có thể xem dữ liệu thật mà không cần chạy bộ thu, thư mục [`data_sample/`](data_sample/) chứa khoảng 200 dòng gần nhất của từng bảng cho một mã, được xuất tự động sau mỗi lần chạy.

> [!NOTE]
> Bản sao mới tải về từ GitHub chưa có `storage/market.db`. Khi đó giao diện vẫn mở được và sẽ báo *"Chưa có dữ liệu"* kèm hướng dẫn. Chạy [bước 1 và bước 2](#quy-trình-đề-xuất) để tạo dữ liệu.

## Cấu trúc thư mục

```
pretrade-tca/
├── src/
│   ├── ssi_api/        # cấu hình .env, đăng nhập và OTP, REST, WebSocket
│   ├── data/           # lược đồ, làm sạch, lưu trữ SQLite, bộ thu, kéo lịch sử
│   ├── finance/        # spread, ước lượng spread, sổ lệnh, tác động, hồ sơ khối lượng, lịch, mô phỏng
│   ├── analytics/      # chỉ số, mô hình spread, hiệu chuẩn, kiểm chứng, xếp hạng
│   └── app/            # giao diện Streamlit
├── scripts/            # check_connection, fetch_history, run_daily, calibrate, schedule_windows.ps1
├── tests/              # 81 kiểm thử tự động
├── data_sample/        # rổ mã đã chốt và mẫu dữ liệu thật
├── docs/               # kiến trúc, dữ liệu, phương pháp
├── report/             # dàn ý báo cáo và bằng chứng kiểm chứng (evidence/)
├── .streamlit/         # giao diện sáng, phông chữ
├── .env.example        # mẫu cấu hình
└── requirements.txt
```

Hai thư mục `storage/` và `logs/` được tạo tự động khi chạy và không có trên GitHub.

## Phương pháp

Trình bày đầy đủ, kèm lý do lựa chọn và giả định, ở [`docs/methodology.md`](docs/methodology.md).

**Spread.** Spread tương đối = (Ask₁ − Bid₁) / Mid × 10⁴ (bps). Nửa spread là chi phí tối thiểu khi lấy thanh khoản bằng lệnh thị trường.

**Spread ước lượng.** Với mã hoặc phiên chưa có sổ lệnh, spread được ước lượng từ nến 1 phút bằng max(1 bước giá, Abdi & Ranaldo 2017), rồi nhân hệ số hiệu chỉnh thật/ước lượng đo được theo từng nhóm thanh khoản. Ước lượng Corwin & Schultz (2012) được tính để đối chiếu.

**Tác động thị trường.** Theo luật căn bậc hai (Almgren và cộng sự, 2005):

$$\text{Impact (bps)} = k \cdot \sigma_{\text{ngày}} \cdot \sqrt{Q / \text{ADV}} \times 10^4$$

với *k* mặc định 0,6 và được hiệu chuẩn lại từ dữ liệu bằng walk-forward. Kyle λ (1985) trên nến 1 phút và Amihud (2002) trên nến ngày được dùng làm thước đo thanh khoản bổ sung.

**Tổng chi phí** = nửa spread + tác động thị trường, quy đổi sang VND theo giá trị lệnh.

**Lịch chia lệnh.** Hồ sơ khối lượng là trung vị tỷ trọng khối lượng theo khung 15 phút qua các phiên. Lịch VWAP phân bổ lệnh theo hồ sơ này; lịch POV giới hạn khối lượng mỗi khung theo trần tỷ lệ tham gia.

**Ngưỡng quy mô** theo Q/ADV: dưới 1%, 1–5%, 5–20% và trên 20% (Kissell 2013), dùng để gợi ý khung thời gian thực thi.

**Kiểm chứng.** Tách tập theo thời gian, đo sai số ngoài mẫu của *k*. So sánh chi phí khi rải lệnh theo lịch VWAP với khi dồn toàn bộ lệnh vào một thời điểm, đối chiếu với VWAP ngày và VWAP chính thức của SSI.

## Kiểm thử

```bash
pytest -q
```

81 kiểm thử bao phủ các hàm tài chính (spread, ước lượng spread, ăn sổ lệnh, tác động, hồ sơ khối lượng, lịch, mô phỏng), quy tắc làm sạch và lưu trữ dữ liệu, cơ chế gia hạn phiên và cơ chế dừng bộ thu đúng giờ. Bộ kiểm thử dùng dữ liệu tổng hợp, không gọi mạng và không cần tài khoản SSI.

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

Môi trường ảo chưa được kích hoạt. Kiểm tra đầu dòng lệnh có `(.venv)` chưa, nếu chưa thì kích hoạt lại rồi chạy lại lệnh.
</details>

<details>
<summary><b>Báo thiếu <code>SSI_API_KEY</code> / <code>SSI_API_SECRET</code></b></summary>

File `.env` chưa tồn tại hoặc nằm sai chỗ. File phải nằm ở thư mục gốc của dự án, cùng cấp với `requirements.txt`, và tên phải chính xác là `.env` (trên Windows, Notepad đôi khi tự thêm đuôi `.txt`).
</details>

<details>
<summary><b>Chờ mãi không đăng nhập được khi chạy <code>run_daily.py</code></b></summary>

Script đang chờ bạn duyệt Smart OTP. Mở app SSI iBoard và duyệt yêu cầu đăng nhập. Nếu hết hạn, script tự gửi lại yêu cầu mới, mặc định chờ tối đa 180 phút (`--otp-wait`).
</details>

<details>
<summary><b>Lỗi 401 hoặc bị đăng xuất giữa chừng</b></summary>

Thường do có một chương trình khác đăng nhập cùng API key trong lúc bộ thu đang chạy. Chỉ chạy một script SSI tại một thời điểm. Nếu `fetch_history.py` bị gián đoạn, chạy lại với `--only-missing`.
</details>

<details>
<summary><b>Giao diện báo "Chưa có dữ liệu"</b></summary>

`storage/market.db` chưa có dữ liệu. Chạy `python scripts/fetch_history.py` để có nến lịch sử. Spread thật và sổ lệnh chỉ có sau khi `run_daily.py` thu ít nhất một phiên.
</details>

<details>
<summary><b>Cổng 8501 đang bị chiếm</b></summary>

Chạy giao diện ở cổng khác: `streamlit run src/app/streamlit_app.py --server.port 8502`.
</details>

## Giới hạn đã biết

- HOSE chỉ công bố 3 mức giá tốt nhất, nên mô hình chỉ đo được thanh khoản **nhìn thấy**. Lệnh ẩn, giao dịch thỏa thuận và lô lẻ nằm ngoài phạm vi.
- Sổ lệnh lịch sử không có sẵn qua API, chỉ thu được theo thời gian thực. Số phiên sổ lệnh vì vậy giới hạn ở những ngày đã tự thu.
- Spread ước lượng từ nến có sai số. Sai số này được đo và công bố trong `report/evidence/spread_accuracy.csv`.
- Hệ số *k* được hiệu chuẩn từ khối lượng gộp theo khung thời gian, không phải từ lệnh của một nhà đầu tư cụ thể, nên có xu hướng cao hơn thực tế.
- Mô phỏng dùng dữ liệu quá khứ và không tính đến phản ứng của thị trường với chính lệnh của người dùng.
- Streaming cần OTP. Nếu refresh token hết hạn vào ngày không ai duyệt OTP, ngày đó sẽ không thu được sổ lệnh.

Mọi con số do công cụ đưa ra là **ước lượng có sai số**, không phải cam kết về chi phí thực tế.

## Tài liệu tham khảo

- Abdi, F., & Ranaldo, A. (2017). A simple estimation of bid-ask spreads from daily close, high, and low prices. *Review of Financial Studies*, 30(12), 4437–4480.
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
