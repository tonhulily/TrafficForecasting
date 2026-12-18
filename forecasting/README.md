# forecasting/ — Dự báo chỉ số tắc đường 15 / 30 / 60 phút (TV1)
 
Tại một thời điểm, dự báo `congestion` (0–1) của từng tuyến × chiều sau **15, 30 và 60 phút**.
Kết quả ghi vào BigQuery để TV4 dựng trang dự báo.
 
| Việc | Nơi |
|---|---|
| Dữ liệu vào | `traffic_gold.features_15min` (đã có sẵn đầu vào và đáp án) |
| Dự báo | `traffic_forecast.predictions` |
| Bảng đánh giá | `traffic_forecast.evaluation` |
 
## Cấu trúc
 
| File | Vai trò |
|---|---|
| `config.py` | Project, vùng, đường dẫn, mốc chia tập theo thời gian |
| `extract.py` | Lấy dữ liệu huấn luyện từ BigQuery **một lần**, lưu parquet |
| `features.py` | Đầu vào, hồ sơ lịch sử của tuyến (không rò rỉ), chia nhóm ngày |
| `train.py` | Huấn luyện mỗi tầm một LightGBM, chấm trên 7 ngày cuối, ghi bảng đánh giá |
| `predict.py` | Dự báo **không huấn luyện lại**, ghi `predictions` |
| `evaluate.py` | Chỉ số, hai cách đoán đơn giản, chấm theo đoạn và theo cả con đường |
 
## Xác thực (không có API key trong code)
 
- **Colab:** `from google.colab import auth; auth.authenticate_user()`, chọn đúng tài khoản Google đã được cấp quyền trên project.
- **Máy cá nhân:** `gcloud auth application-default login`.
 
Quyền cần có:
 
| Việc | Quyền |
|---|---|
| `extract`, `train` (không `--write-bq`) | BigQuery Job User (project), Data Viewer (`traffic_gold`) |
| `train --write-bq`, `predict` | Thêm Data Editor trên dataset `traffic_forecast` |
 
**Không ghi vào** `traffic_gold`, `traffic_silver`, `traffic_live`, `traffic_sync`. **Không chạy trên `processing-vm`.**
 
## Dữ liệu và mô hình nằm ở đâu
 
Repo **chỉ chứa code**. Dữ liệu parquet, mô hình (`lgbm_h*.txt`) và hồ sơ lịch sử (`profile_h*.parquet`)
nằm trong thư mục `FORECAST_WORK`, không có trong repo (đã loại trong `.gitignore`).
 
**Cách A (khuyên dùng): dùng mô hình TV1 đã huấn luyện, chỉ chạy `predict`.**
1. Mở thư mục Drive của TV1: https://drive.google.com/drive/folders/1uj44888apoy11nOVY-4TO3ECOfEvcKu2?usp=drive_link
2. Bấm vào tên thư mục ở phía trên → **Sắp xếp (Organize) → Thêm lối tắt (Add shortcut) → Drive của tôi (My Drive)**.
   Giữ nguyên tên `tv1_forecasting`, khi đó đường dẫn giống hệt trong hướng dẫn bên dưới:
   `FORECAST_WORK=/content/drive/MyDrive/tv1_forecasting`.
3. Chạy phần thiết lập trong mục "Chạy trong Colab", kiểm tra bằng `!ls $FORECAST_WORK` (phải thấy `lgbm_h15.txt`),
   rồi **nhảy thẳng tới bước 3 (`predict`)**.
 
Thư mục này chỉ cấp quyền xem. `predict` chỉ đọc nên chạy được, còn `extract` và `train` sẽ không ghi được vào đó.
 
**Cách B (tuỳ chọn): tự tái tạo từ đầu** theo thứ tự `extract` → `train` → `predict`.
Đặt `FORECAST_WORK` trỏ vào một thư mục Drive **của riêng bạn** (không phải thư mục chung ở trên).
`extract` quét ~3,3 GB, tính vào hạn mức miễn phí chung của cả nhóm, nên chỉ làm khi thật sự cần.
 
Cả hai cách đều cần tài khoản Google đăng nhập trong Colab đã được cấp quyền BigQuery (xem mục Xác thực).
 
## Chạy trong Colab
 
```python
from google.colab import auth, drive
auth.authenticate_user()
drive.mount('/content/drive')
 
!git clone https://github.com/tonhulily/TrafficForecasting.git   # nếu chưa merge vào main: thêm -b tv1-forecasting
%cd TrafficForecasting
!pip install -q -r forecasting/requirements.txt
%env FORECAST_WORK=/content/drive/MyDrive/tv1_forecasting
```
 
`FORECAST_WORK` là nơi lưu parquet, mô hình (`lgbm_h*.txt`) và hồ sơ lịch sử (`profile_h*.parquet`).
Để trên Drive thì không mất khi phiên Colab kết thúc. Mặc định (không đặt biến) là thư mục `artifacts/`.
 
### 1) Lấy dữ liệu (chỉ cách B; một lần, quét ~3,3 GB)
```
!python -m forecasting.extract --dry-run    # xem trước dung lượng quét
!python -m forecasting.extract
```
Cả nhóm dùng chung 1 TiB miễn phí mỗi tháng, đừng chạy lặp lại khi đã có file parquet.
 
### 2) Huấn luyện và đánh giá (chỉ cách B; khoảng 10–15 phút trên Colab)
```
!python -m forecasting.train --write-bq
```
Sinh ra `lgbm_h{15,30,60}.txt`, `profile_h{15,30,60}.parquet`, `eval_full.csv`, và ghi `traffic_forecast.evaluation`.
 
### 3) Ghi dự báo (cả hai cách)
```
!python -m forecasting.predict --start 2026-12-09 --end 2026-12-15   # 7 ngày kiểm tra, cho TV4 dựng trang
```
 
## Chạy lại sáng 29/12 (và 30/12)
 
Dữ liệu mới có trên BigQuery từ khoảng 07:40, nên **chạy sau 08:00**. Không huấn luyện lại:
```
!python -m forecasting.predict --dry-run      # kiểm tra trước: số dòng mỗi ngày
!python -m forecasting.predict                # tự tính: từ ngày sau ngày cuối đã có đến hết hôm qua
```
Hoặc chỉ định rõ: `--start 2026-12-16 --end 2026-12-28`.
Mỗi ngày được xoá dự báo cũ rồi ghi lại, nên chạy lại không bị trùng dòng. Ngày chưa có dữ liệu đặc trưng
sẽ được bỏ qua và **không** xoá dự báo cũ. Sau khi chạy xong, báo TV4 cập nhật và kiểm tra dashboard.
 
## Quy tắc chống rò rỉ
 
- Chia tập **theo thời gian**: học các ngày trước, kiểm định 02–08/12 (early stopping), chấm trên **09–15/12**.
- Dòng học chỉ giữ khi đáp án của nó xảy ra trước ranh giới tập kiểm định / test.
- Bỏ các ô nội suy (`imputed_share > 0`) khi học, khi chấm và khi dự báo, vì chúng được tính từ cả mốc phía sau.
- Hồ sơ lịch sử của tuyến (`hist_h`) chỉ tính từ ngày học; với dòng học thì bỏ chính nhóm ngày của nó (5 nhóm).
- `ts_15min` là UTC. Ngày và `minute_of_day`, `dow` theo giờ Việt Nam. Các mốc cắt trong `config.py` đã đổi múi giờ sẵn.
 
## Kết quả trên 09–15/12 (MAE, thang 0–1, cả ngày)
 
| Tầm | Giữ nguyên hiện tại | Trung bình lịch sử | LightGBM |
|---|---|---|---|
| 15 phút | 0,0654 | 0,0706 | **0,0601** |
| 30 phút | 0,0692 | 0,0620 | **0,0583** |
| 60 phút | 0,0783 | 0,0620 | **0,0602** |
 
Theo cả con đường (trung bình các đoạn cùng `road_name`): 0,0435 / 0,0429 / 0,0447, cũng thấp hơn cả hai cách đoán đơn giản.
Bảng đầy đủ (giờ cao điểm, RMSE, trúng đúng mức, bắt được ca tắc, báo tắc là đúng) nằm ở `traffic_forecast.evaluation`.
 
## Hạn chế đã biết
 
- Mô hình bắt được khoảng 40–50% ca tắc thật (mức "Tắc" chỉ chiếm ~4–5% dữ liệu), thấp hơn cách "giữ nguyên hiện tại";
  đổi lại khi báo tắc thì đúng khoảng 75–78%.
- Dự báo không có các ô nội suy nên dashboard có thể thấy vài khoảng trống.
- Khoảng 14% dòng không có `road_name` nên không nằm trong phần chấm theo cả con đường.
 