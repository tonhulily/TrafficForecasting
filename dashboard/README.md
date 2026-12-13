# Dashboard Giao thông Hà Nội — TV4

Dashboard **6 trang** theo `HUONG_DAN_TV4.md` (mục 6 + mục 8/việc 6): Tổng quan · Theo giờ · Top tuyến · Bản đồ · So sánh nguồn · **Hiện tại** (traffic_live).

Chạy hoàn toàn phía máy bạn (không cần server, không tốn quota BigQuery khi xem).
Dashboard hiện đang chạy **dữ liệu DEMO** — làm các bước dưới đây để nối dữ liệu thật từ BigQuery.

## Cấu trúc

```
dashboard/
├── index.html            # Giao diện (mở bằng trình duyệt)
├── css/                  # Style + Leaflet
├── js/app.js             # Logic dashboard
├── js/vendor/            # Chart.js, Leaflet (đã tải sẵn, chạy offline)
├── data/                 # 5 file CSV — nơi bạn "kết nối" dữ liệu thật
├── sql/                  # SQL xuất dữ liệu từ BigQuery (đánh số theo thứ tự)
└── gen_demo_data.py      # Sinh lại dữ liệu demo (tùy chọn)
```

## Nối dữ liệu thật (làm một lần, ~15 phút)

### Bước 0 — Cài gcloud và đăng nhập
Chỉ máy nào chạy export mới cần. Xem https://cloud.google.com/sdk/docs/install.
Nếu bạn xuất CSV qua giao diện web BigQuery Studio thì **không cần bước này**.

### Bước 1 — Tạo bảng tổng hợp `traffic_viz` (trùng việc 2 của TV4)
1. Vào **BigQuery Studio** (project `project-1e7fe284-72ce-467c-baf`), *More → Query settings → Location = `us-central1`*.
2. Mở `sql/00_tao_bang_traffic_viz.sql`, dán vào query mới, bấm **Run** (quét ~1 GB).
3. Bấm **Schedule** → Daily, 05:00, vùng `us-central1`, không chọn bảng đích.
   → 4 bảng `daily`, `heatmap`, `top_duong`, `ban_do_cao_diem` tự cập nhật mỗi sáng.

### Bước 2 — Xuất 5 file CSV
Chạy lần lượt `sql/01…05`, sau mỗi câu bấm **Save results → CSV (local file)** và lưu vào `dashboard/data/` **đúng tên**:

| File SQL | Lưu thành | Nội dung |
|---|---|---|
| `01_daily.sql` | `data/daily.csv` | Số liệu theo ngày (trang Tổng quan) |
| `02_heatmap.sql` | `data/heatmap.csv` | Heatmap thứ × giờ (trang Theo giờ) |
| `03_top_duong.sql` | `data/top_duong.csv` | Xếp hạng đường tắc (trang Top tuyến) |
| `04_ban_do_cao_diem.sql` | `data/ban_do_cao_diem.csv` | ~6.300 tuyến có hình WKT (trang Bản đồ) |
| `05_so_sanh_nguon.sql` | `data/so_sanh_nguon.csv` | TomTom vs HERE (trang So sánh nguồn) |
| `06_live.sql` | `data/live.csv` | Mốc 5 phút mới nhất từ `traffic_live` (trang Hiện tại) |

### Bước 3 — Tắt cờ DEMO
Xoá `data/_meta.json` (hoặc sửa `"demo": false`) để bỏ nhãn DEMO trên dashboard.

### Bước 4 — Mở dashboard
```bash
cd dashboard
python3 -m http.server 8000
# mở http://localhost:8000
```
> ⚠️ Phải mở qua `http://localhost`, không double-click `index.html` (trình duyệt chặn đọc file qua `file://`). Nếu vẫn muốn mở trực tiếp: dashboard có sẵn khung **kéo-thả CSV** dự phòng khi không tải được dữ liệu.

### Bước 5 — Cập nhật định kỳ
Sau khi lịch 05:00 chạy, chỉ cần lặp lại **Bước 2** (xuất đè 5 file CSV) khi muốn số liệu mới.

## Cập nhật tự động (không cần xuất tay)

Dùng `export_bigquery.py` — script chạy trên máy bạn, đọc SQL trong `dashboard/sql/` và đè CSV.
Dashboard (trang 6) tự đọc lại `live.csv` mỗi 5 phút → bản đồ "Hiện tại" tươi theo nhịp của `traffic_live`.

**Chuẩn bị một lần:**
```bash
# 1. Cài Google Cloud CLI: https://cloud.google.com/sdk/docs/install
# 2. Đăng nhập bằng tài khoản được nhóm cấp quyền (mở trình duyệt):
gcloud auth application-default login
# 3. Cài thư viện (đã cài sẵn trong .venv của dự án):
.venv/bin/pip install google-cloud-bigquery
```

**Chạy thử:**
```bash
.venv/bin/python dashboard/export_bigquery.py --live   # chỉ live.csv
.venv/bin/python dashboard/export_bigquery.py --all    # cả 6 file
```
Kết quả in ra `OK daily.csv: N dòng`…; lỗi hoặc 0 dòng thì **giữ file cũ**, không đè.

**Đặt lịch (cron):** `crontab -e` rồi thêm (đổi `<user>` thành tên máy bạn):
```cron
*/5 * * * * cd /home/<user>/Project/TrafficForecasting && .venv/bin/python dashboard/export_bigquery.py --live >> dashboard/export.log 2>&1
30 6 * * *  cd /home/<user>/Project/TrafficForecasting && .venv/bin/python dashboard/export_bigquery.py --static >> dashboard/export.log 2>&1
```
→ live.csv tươi mỗi 5 phút, 5 file tĩnh tươi mỗi sáng. Xem nhật ký: `dashboard/export.log`.

**Lưu ý:** script chỉ **đọc** BigQuery (không ghi), mỗi lần chạy quét vài MB (trong hạn miễn phí).
Mức tươi cuối cùng phụ thuộc nhịp TV3 nạp `traffic_live` vào BigQuery (hiện mỗi giờ, phút 37).

## Chuyển sang Looker Studio (bản chính thức để nộp)

Dashboard HTML này dùng làm **bản mẫu tham khảo** (bố cục, màu sắc, cách tính). Bản nộp nhóm vẫn là link Looker Studio theo mục 6 của hướng dẫn — mỗi trang của HTML tương ứng 1 trang Looker Studio:

| Trang HTML | Nguồn dữ liệu ở Looker Studio |
|---|---|
| 1. Tổng quan | bảng `traffic_viz.daily` |
| 2. Theo giờ | bảng `traffic_viz.heatmap` (sắp `thu` theo `thu_so`) |
| 3. Top tuyến | bảng `traffic_viz.top_duong` |
| 4. Bản đồ | bảng `traffic_viz.ban_do_cao_diem` — biểu đồ **Google Maps** với `geom`; nếu không vẽ được đường, dùng bubble map theo điểm giữa (SQL câu (d) mục 4 của hướng dẫn) |
| 5. So sánh nguồn | **Custom query** = `sql/05_so_sanh_nguon.sql` |
| 6. Hiện tại | **Custom query** = `sql/06_live.sql` (sửa 3 chỗ theo mục 8 của hướng dẫn). Data freshness của nguồn này chọn **mức ngắn nhất** |

Bộ màu 4 mức dùng chung: thoảng `#1F9D55` · đông `#C9A000` · ùn `#E07A00` · tắc `#C00000`.

## Ghi chú kỹ thuật

- **Giờ:** mọi số liệu đã theo giờ Việt Nam (SQL export lo phần `AT TIME ZONE 'Asia/Ho_Chi_Minh'`).
- **Thang màu:** liên tục từ xanh → vàng → cam → đỏ với mốc 0,2 / 0,4 / 0,6 (đúng `level` mục 3 của hướng dẫn).
- **Bản đồ:** nền OpenStreetMap cần internet; bản thân các thư viện đã lưu sẵn trong repo nên phần còn lại chạy offline.
- **Dữ liệu demo:** sinh bởi `gen_demo_data.py`, chỉ đúng *định dạng*, không đúng số liệu thật — đừng dùng demo để nộp báo cáo.
