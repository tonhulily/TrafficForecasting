# TV1 · Dự báo ùn tắc Hà Nội

Dự báo `congestion` trên thang 0–1 cho từng đoạn OSM × chiều sau 15, 30 và 60 phút. TV4 lấy `congestion_pred` của mô hình `final_index` và đối chiếu với thực tế theo `target_ts`. Xem [tài liệu bàn giao](TV4_BAN_GIAO.md) để truy vấn hai bảng và xuất CSV cho trang Dự báo.

## 1. Chuẩn bị

Chạy từ **thư mục cha của `forecasting/`** trên máy cá nhân hoặc Colab CPU. Không dùng `processing-vm`. Các module Python chạy độc lập với notebook.

| Tệp | Việc thực hiện |
|---|---|
| `config.py` | Lịch, các mốc chia tập, lựa chọn mô hình và thư mục từng lần chạy |
| `extract.py` | Đọc Gold, kiểm tra chất lượng và tái sử dụng Parquet |
| `features.py` | Lưới thời gian, độ trễ, hồ sơ lịch sử và 80 đặc trưng |
| `train.py` | Huấn luyện 9 mô hình, chọn trọng số, xuất đánh giá sáu ngày |
| `models.py` | Đọc và kiểm tra mô hình, tính dự báo |
| `evaluate.py` | Chấm hai baseline và Final, kiểm chứng 16–22/12 |
| `predict.py` | Lệnh riêng để đọc kết quả có sẵn hoặc dự báo ngày mới |
| `publish.py`, `storage.py` | Kiểm tra tệp, khóa, schema và ghi BigQuery |
| `test_forecast.py` | Kiểm thử không cần dữ liệu riêng |

### Trên máy cá nhân

Ví dụ với Python 3.11 hoặc 3.12. Đặt `FORECAST_WORK` thành đường dẫn thực của thư mục chứa `TV1_final_20261221_r2`.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r forecasting/requirements.txt
python -m unittest forecasting.test_forecast
export FORECAST_WORK="$HOME/tv1_forecasting"
```

Nếu dùng Google Cloud CLI, chạy `gcloud auth application-default login` trước khi cần BigQuery. Thiết lập xác thực trên môi trường của bạn, giữ khóa và dữ liệu ngoài Git.

### Trên Colab

Mở một notebook trống. Khi đã có mã Python tại gốc repo hoặc thư mục giải nén, chuyển đến thư mục đó bằng `%cd` rồi chạy ô sau. Nguồn trên Drive cần nằm tại `MyDrive/tv1_forecasting/TV1_final_20261221_r2/`. Giữ cả thư mục, gồm chín mô hình, hồ sơ lịch sử, `data/` và kết quả từng kỳ.

```python
from google.colab import auth, drive
drive.mount("/content/drive")
%env FORECAST_WORK=/content/drive/MyDrive/tv1_forecasting
%pip install -q -r forecasting/requirements.txt
!python -m unittest forecasting.test_forecast
```

Trong Colab, đặt dấu `!` trước các lệnh `python -m ...` bên dưới. Gọi `auth.authenticate_user()` trong ô Python riêng trước khi đọc hoặc ghi BigQuery. Chọn tài khoản được cấp quyền trên project. Khi xem trước dữ liệu đã chấm ở mục 2, chỉ cần quyền đọc Drive.

## 2. Đã có kết quả Final trên Drive

**Bỏ qua huấn luyện.** Xem trước sáu ngày 09 và 11–15/12/2026. Chương trình đọc bộ hoàn chỉnh gần nhất khớp phiên bản hoặc bộ chỉ định bằng `--result`.

```bash
python -m forecasting.predict --period 09_15_bo_10
```

Kiểm tra đường dẫn, 18 tổ hợp ngày × tầm, **8.380.356** dòng dự báo và **36** dòng đánh giá. Nếu đúng và đã sẵn sàng ghi, chạy lại lệnh với `--result TEN_THU_MUC_CHA --write-bq`. Dùng đúng tên vừa in, ví dụ tên bắt đầu bằng `result_6ngay_`. Không thêm phần `/09_15_bo_10` vào đối số này. Chỉ một tiến trình được ghi cùng kỳ tại một thời điểm.

## 3. Kiểm chứng đủ bảy ngày

Sau **08:00 ngày 23/12/2026**, giờ Việt Nam, khi Gold đã đủ dữ liệu tới hết 22/12, chạy lần lượt hai lệnh sau. Bước đầu đọc mô hình đã chốt, kiểm tra dữ liệu lịch sử, chấm bảy ngày và xuất `tv1_final_16_22.zip` cùng 21 tệp Parquet. Bước hai kiểm tra bộ đã tạo.

```bash
python -m forecasting.evaluate
python -m forecasting.predict --period 16_22
```

Nếu đã chấm kỳ này bằng bản Final trên Colab, có thể bỏ qua lệnh đầu. Sau khi kiểm tra đủ 21 tổ hợp và 36 dòng đánh giá, dùng `--result` như mục 2 rồi thêm `--write-bq`. Đối chiếu hai bảng theo mục 1 và 4 của [tài liệu TV4](TV4_BAN_GIAO.md). Chỉ thông báo cho TV4 những ngày thực sự đã nạp.

## 4. Lệnh riêng để cập nhật ngày mới

**Sau 08:00 ngày 29/12**, khi Gold đủ đến hết 28/12, lệnh dưới đây đọc đặc trưng mới, dự báo 23–28/12 và ghi bảng. Không học lại. Lệnh yêu cầu đúng mô hình đã lưu. Trước đó cần hoàn tất kỳ 16–22/12 để các ngày trên dashboard nối tiếp nhau.

```bash
python -m forecasting.predict --period 23_28 --write-bq
```

Muốn xem trước, bỏ `--write-bq`. Bước xem trước của hai kỳ cập nhật vẫn đọc Gold và lưu tệp mới. Để nạp chính bộ đã xem mà không tính lại, truyền thêm `--result` theo tên thư mục `refresh_...` đã in. Sau 08:00 ngày 30/12, tùy chọn chạy `python -m forecasting.predict --period 29 --write-bq`. Báo TV4 kiểm tra ngày mới nhất và làm mới dashboard. Không cần lập lịch hằng ngày.

## 5. Huấn luyện từ đầu khi cần tái tạo

Dùng một thư mục riêng. Lệnh train tự đọc hoặc dùng lại Parquet nếu còn hợp lệ. Lệnh `python -m forecasting.extract` là tùy chọn nếu muốn tải trước. Không chạy lặp lại trên dữ liệu mới vì cả nhóm dùng chung hạn mức truy vấn.

```bash
export FORECAST_WORK="$HOME/tv1_tai_tao"
python -m forecasting.train
```

Kết quả gồm `models_*/`, báo cáo `tv1_final_6ngay.zip`, các tệp dự báo và `model_ref.json`. Với bộ tự huấn luyện, truyền `--model DUONG_DAN_DEN_model_ref.json` cho cả `evaluate` và `predict`. Khi bỏ tham số này chương trình chọn bộ Final đã đánh giá ngày 22/12. Đối chiếu kết quả mới trước khi ghi vào bảng chung.

## 6. Đầu ra và quyền truy cập

- Project `project-1e7fe284-72ce-467c-baf`, vùng `us-central1`. Cần quyền tạo job trên project, quyền đọc Gold khi lấy dữ liệu mới và quyền ghi dataset `traffic_forecast` khi nạp. Nếu dataset chưa tồn tại và thiếu quyền tạo, nhờ quản trị viên tạo ở đúng vùng.
- `traffic_forecast.predictions` có 9 cột theo hợp đồng TV1. Mỗi khóa `(osm_way_id, direction, forecast_ts, horizon_min)` có một dự báo. Phân vùng theo ngày gốc tại Việt Nam, cụm theo `osm_way_id, horizon_min`. Thời điểm lưu theo UTC.
- `traffic_forecast.evaluation` gồm MAE, RMSE, độ đúng bốn mức, recall và precision mức Tắc cho ba mô hình × ba tầm × hai phạm vi × hai mức tổng hợp. Mỗi kỳ đánh giá có 36 dòng. Cập nhật cuối tháng chỉ ghi bảng dự báo.
- Khi có `--write-bq`, mã kiểm tra dữ liệu, nạp vào bảng tạm rồi thay các ngày đã chọn trong một giao dịch. Nếu mất kết nối sau khi gửi job, kiểm tra trạng thái và hai bảng trước khi thử lại. Ngày 10/12 có thể còn dữ liệu cũ của lần khác. Lọc đúng phiên bản khi hiển thị.
- Chỉ ghi dataset `traffic_forecast`. Không ghi vào `traffic_gold`, `traffic_silver`, `traffic_live` hoặc `traffic_sync`. Không đưa khóa, mô hình, dữ liệu hoặc kết quả Drive vào Git.

## Mô hình và dữ liệu

- Dữ liệu nguồn là `traffic_gold.features_15min`. Lần đánh giá ngày 22/12 dùng 17.678.327 dòng. Loại 07/11, 09/11 và 10/12/2026, chỉ lấy `imputed_share = 0`. Ngày 10/12 có sự cố API theo xác nhận của nhóm. Bỏ cả nhãn rơi vào ngày đó, không dùng làm lịch sử cho 11/12 hay 17/12.
- Tuần đầu tạo lịch sử. Học từ 12/11 đến hết 01/12, chọn số vòng trên 02–04/12, chọn tỷ trọng và ngưỡng trên 05–08/12. Huấn luyện lại đến hết 08/12, cố định 9 mô hình LightGBM 4.6.0 và hồ sơ lịch sử. Mỗi tầm có hai hồi quy và một bộ phân loại bốn mức.
- Dự báo `final_index` dùng tổ hợp hồi quy. Bộ phân loại trực tiếp `final_class` dùng để phân tích thêm. Đánh giá theo đoạn × chiều và trung bình theo tên đường, cả ngày và giờ cao điểm. Hai mốc so sánh là giữ nguyên hiện tại và trung bình lịch sử theo mốc 15 phút, tách ngày thường và cuối tuần.
- Sáu ngày 09, 11–15/12 là đánh giá hồi cứu. Số lượt chấm ít hơn số dự báo vì cần nhãn và quan sát sạch ở đích. Không dùng kết quả này làm điểm của tuần 16–22/12.
- Khi chạy kiểm chứng, xem thêm `common_origins.csv` để so ba tầm trên cùng các điểm xuất phát. Nếu Gold đổi cách hợp nhất nguồn, ghi nhận thay đổi. Dữ liệu nạp theo ngày, không đo độ trễ dự báo trực tiếp theo thời gian thực.

## So sánh sai số trên sáu ngày hợp lệ

MAE theo đoạn × chiều trên ngày 09 và 11–15/12/2026. Mỗi hàng dùng chung các quan sát có đích hợp lệ của tầm đó. MAE càng nhỏ càng tốt.

| Phạm vi | Tầm | Giữ nguyên hiện tại | Trung bình lịch sử | Final |
|---|---:|---:|---:|---:|
| Cả ngày | 15 phút | 0,06525 | 0,06790 | **0,05480** |
| Cả ngày | 30 phút | 0,06955 | 0,06017 | **0,05231** |
| Cả ngày | 60 phút | 0,07907 | 0,06043 | **0,05421** |
| Giờ cao điểm | 15 phút | 0,05774 | 0,06397 | **0,04930** |
| Giờ cao điểm | 30 phút | 0,07604 | 0,06533 | **0,05709** |
| Giờ cao điểm | 60 phút | 0,08990 | 0,06718 | **0,06129** |

Nguồn là bảng `evaluation` của lần chạy Final ngày 22/12. Xem mục 4 của [tài liệu TV4](TV4_BAN_GIAO.md) để lấy thêm RMSE, tỷ lệ đúng mức, recall và precision của mức Tắc. Tuần kiểm chứng 16–22/12 cần được báo cáo riêng.
