# TV1 · Dự báo ùn tắc Hà Nội với Final_22

Final_22 dự báo chỉ số ùn tắc từ 0 đến 1 cho từng đoạn OSM và chiều di chuyển ở ba tầm 15, 30 và 60 phút. Nhóm huấn luyện lại đến hết **22/12/2026** và đánh giá hồi cứu trên các ngày gốc **23–28/12/2026** theo giờ Việt Nam.

**Trạng thái ngày 29/12/2026.** TV1 đã nạp và đối chiếu 8.398.056 dòng dự báo, đủ 18 nhóm ngày × tầm, không có khóa trùng và đủ 36 dòng đánh giá. Phiên bản đã chốt là `tv1_final22_23_28_v1_ea01ae63131c`. Để cập nhật giao diện, TV4 chỉ cần [xuất lại CSV và kiểm tra trang Dự báo](TV4_BAN_GIAO.md). Đẩy mã lên GitHub không chạy mô hình và không cập nhật CSV.

## 1. Chọn lệnh theo công việc

Chạy từ thư mục gốc `TrafficForecasting`, nơi có cả `forecasting/` và `dashboard/`. Các lệnh Python dưới đây dùng môi trường đã cài theo mục 2.

| Việc cần làm | Lệnh | Truy cập dữ liệu |
|---|---|---|
| Kiểm thử code | `python -m unittest -v forecasting.test_forecast` | Bộ giả lập nhỏ, không cần tài khoản |
| Đọc lại 18 tệp và bảng điểm đã lưu | `python -m forecasting.predict --period 23_28` | Chỉ đọc bộ kết quả cục bộ |
| Kiểm tra cả hai bảng và phiên bản TV4 sẽ đọc | `python -m forecasting.publish --verify-bq` | Đọc bộ kết quả và BigQuery |
| Tính lại dự báo, chấm điểm và so với Final_08 | `python -m forecasting.evaluate` | Dùng mô hình đã lưu, ghi ra thư mục mới |
| Thử huấn luyện lại từ hai tệp có nhãn | `python -m forecasting.train` | Tạo bộ mô hình riêng |
| Đọc dữ liệu học trực tiếp từ Gold | `python -m forecasting.extract` | Truy vấn BigQuery hoặc dùng bộ nhớ đệm |

Khi chỉ cần demo, bỏ qua huấn luyện và nạp lại. Các lệnh đọc BigQuery vẫn tính vào hạn mức truy vấn.

## 2. Môi trường và dữ liệu

Dùng Python 3.11 hoặc 3.12 và LightGBM 4.6.0. Môi trường riêng dưới đây tách thư viện TV1 khỏi môi trường của dashboard.

```bash
python3 -m venv forecasting/.venv
source forecasting/.venv/bin/activate
python -m pip install -r forecasting/requirements.txt
python -m unittest -v forecasting.test_forecast
export FORECAST_WORK="$HOME/tv1_forecasting"
```

Trên macOS, nếu LightGBM báo thiếu `libomp.dylib`, cài `libomp` bằng Homebrew. Khi cần BigQuery, dùng thông tin xác thực mặc định của Google Cloud, ví dụ `gcloud auth application-default login` trên máy cá nhân. Project `project-1e7fe284-72ce-467c-baf` dùng vùng `us-central1`. Chạy trên máy cá nhân hoặc Colab CPU. Tránh dùng máy xử lý chung `processing-vm`.

Trong Colab, chuyển thư mục làm việc đến gốc repo đã tải lên. Ví dụ dưới đây dùng thư mục `/content/TrafficForecasting`.

```python
%cd /content/TrafficForecasting
from google.colab import drive
drive.mount("/content/drive")
%env FORECAST_WORK=/content/drive/MyDrive/tv1_forecasting
%pip install -q -r forecasting/requirements.txt
!python -m forecasting.predict --period 23_28
```

Trước khi chạy lệnh cần BigQuery trong Colab, dùng `from google.colab import auth` và `auth.authenticate_user()`. Đặt `!` trước lệnh terminal. Có thể truyền `--work` thay cho biến môi trường. Nếu bỏ cả hai, chương trình dùng `artifacts/` dưới thư mục hiện tại.

### Các thư mục dưới FORECAST_WORK

| Đường dẫn tương đối | Khi nào cần |
|---|---|
| `TV1_thu_nghiem_2212/ea01ae63131c6cdf/dashboard_20261229_165838_807178_aae9a2/23_28/` | Xem trước hoặc đối chiếu BigQuery. Cần `complete.json`, 18 tệp `pred_*.parquet` và `evaluation.parquet` |
| `TV1_thu_nghiem_2212/ea01ae63131c6cdf/models/` | Tính lại dự báo. Chứa `finished.json`, `profile.npz` và chín mô hình |
| `TV1_final_20261221_r2/data/` | Hai tệp huấn luyện đã kiểm chứng và dữ liệu quan sát tháng 12 được tái sử dụng từ bản cũ |
| `TV1_final_20261221_r2/refresh_20261229_103926_824582/23_28/` | `complete.json` chỉ tới dữ liệu kiểm tra. 18 tệp dự báo cũ dùng để so sánh theo khóa với Final_08 |

Giữ cả hai thư mục trên Drive. Mã nguồn không chứa tệp mô hình, Parquet, khóa truy cập hay CSV của dashboard. Người mới chỉ có repo có thể chạy kiểm thử hoặc học từ Gold nếu được cấp quyền.

## 3. Huấn luyện và đánh giá

| Giai đoạn | Dữ liệu năm 2026 | Công việc |
|---|---|---|
| Tạo lịch sử ban đầu | 05–11/11 | Tạo lưới thời gian và thống kê ban đầu |
| Học ban đầu | 12/11–15/12 | Học mô hình trên mẫu theo ngày |
| Dừng sớm | 16–18/12 | Chọn số vòng theo từng mô hình |
| Phối hợp dự báo | 19–22/12 | Chọn trọng số giảm MAE, khảo sát ngưỡng phân loại |
| Học lại | Đến hết 22/12 | Học lại từ đầu với số vòng đã chọn, 2.000.000 mẫu mỗi mô hình trong lần công bố |
| Kiểm tra | 23–28/12 | Cố định mô hình và hồ sơ, dự báo bằng quan sát sẵn có tại mỗi mốc |

Loại ngày 07/11, 09/11 vì thiếu lượt thu và 10/12 vì sự cố API. Mỗi mẫu học cần số đo trực tiếp tại mốc gốc và mốc đích, đúng đoạn và chiều. Bỏ các đích vượt ranh giới tập. Lịch sử dùng đúng ngày trên lịch, nên ngày trống không làm dịch dữ liệu tuần trước. Các mốc 15 phút được tính từ đầu ô gốc đến đầu ô đích. Đặc trưng của ô gốc chỉ có đủ khi ô đó kết thúc.

Mỗi tầm có ba mô hình LightGBM dùng cùng 80 đặc trưng. Nhánh `now` dự báo phần chênh so với chỉ số hiện tại. Nhánh `score` dự báo phần chênh so với trung bình của chỉ số hiện tại và trung bình lịch sử tại khung giờ đích. Mỗi nhánh cộng lại giá trị tham chiếu rồi giới hạn trong [0, 1]. Đầu ra `final_index` là tổng có trọng số của hai nhánh. Nhánh phân loại `level` dùng để phân tích bổ sung.

| Tầm | Trọng số score | Trọng số now | Vòng level | Vòng score | Vòng now |
|---|---:|---:|---:|---:|---:|
| 15 phút | 0,75 | 0,25 | 292 | 519 | 520 |
| 30 phút | 0,40 | 0,60 | 301 | 520 | 520 |
| 60 phút | 0,75 | 0,25 | 292 | 440 | 520 |

Chương trình tính nhãn kiểm tra từ quan sát sạch tại đúng `t + h`. Không đưa cột nhãn vào đặc trưng. Các đích sang 29/12 vẫn có dự báo nhưng không được chấm trong kỳ này. Cùng một tầm, các mô hình được chấm trên cùng tập khóa. Ở cấp tên đường, chương trình bỏ tên trống, tính trung bình theo tên và thời điểm rồi mới phân mức.

### Kết quả cả ngày trên bộ đã công bố

| Tầm | Số lượt chấm theo đoạn × chiều | MAE giữ nguyên | MAE lịch sử | MAE Final_22 | RMSE Final_22 | Đúng mức đoạn × chiều | Đúng mức theo tên đường |
|---|---:|---:|---:|---:|---:|---:|---:|
| 15 phút | 2.122.323 | 0,06475 | 0,06593 | 0,05413 | 0,09081 | 78,32% | 84,07% |
| 30 phút | 2.707.902 | 0,06871 | 0,05868 | 0,05152 | 0,09055 | 80,16% | 85,38% |
| 60 phút | 2.664.359 | 0,07778 | 0,05886 | 0,05268 | 0,09245 | 79,78% | 85,00% |

Gộp theo 7.494.584 lượt hợp lệ ở cấp đoạn × chiều, MAE đạt 0,05267, giảm 1,16% so với Final_08 chấm trên cùng các khóa. Độ đúng bốn mức đạt 79,50%. Mô hình phát hiện 49,26% lượt Tắc thực tế, và 77,11% cảnh báo Tắc là đúng. Ở cấp tên đường, độ đúng đạt 84,87% trên 918.658 lượt. Tập mẫu của từng tầm khác nhau do thiếu số đo ở đích. Không suy ra tầm xa luôn dễ hơn từ các MAE này.

## 4. Tái tạo hoặc thử nghiệm

**Từ bộ đã chốt.** Chạy `python -m forecasting.evaluate` để tính lại 18 tệp dự báo và 36 dòng đánh giá. Chương trình đối chiếu 288 nhóm theo ngày và 18 nhóm độ phủ, sau đó tạo `dashboard_<mã lần chạy>/23_28/` mới cạnh thư mục `models/`. Tệp `TV1_So_sanh_08_22.zip` chứa kết quả theo tầm, theo ngày, bảng gộp và ma trận nhầm lẫn. Dùng `--without-reference` nếu chỉ thiếu dự báo của Final_08. Cách này vẫn cần tệp mô tả dữ liệu quan sát, vẫn so với hai phương pháp cơ sở và kiểm tra 36 dòng.

**Học lại ở thư mục riêng.** Dùng `python -m forecasting.train` với hai tệp đã lưu trên Drive, hoặc chạy cặp lệnh sau nếu chỉ có quyền đọc Gold. Thay đường dẫn ở lệnh thứ hai bằng thư mục `models` mà lệnh thứ nhất in ra.

```bash
python -m forecasting.train --from-gold
python -m forecasting.evaluate --model-dir "/duong/dan/den/models" --without-reference
```

Nguồn Gold là `traffic_gold.features_15min`. Tham số `--from-gold` tải hai phần dữ liệu có nhãn. Lần đánh giá tương ứng đọc riêng 23–28/12 không kèm nhãn. Mã kiểm tra chi phí trước truy vấn và lưu dữ liệu vào `final22_cache/`. Khi cùng mã và đầu vào, có thể chạy lại lệnh huấn luyện để dùng các mô hình đã lưu. Kết quả nằm trong `retrain_final22/`, có mã riêng và không được nạp bằng lệnh công bố. Gold có thể đã được xử lý lại sau ngày 29/12 nên điểm học lại có thể khác báo cáo.

## 5. Quy tắc ghi BigQuery

**Kỳ đã chốt.** Dùng `python -m forecasting.publish --verify-bq` nếu cần đối chiếu. Nếu kết quả đã khớp, dừng tại đó. Chỉ trong trường hợp phục hồi đúng trạng thái trước lần chuyển phiên bản, lệnh `python -m forecasting.publish --write-bq` mới có thể chuyển từ đợt Final_08 đã xác minh, sau khi nhập `GHI FINAL22`. Chương trình kiểm tra dữ liệu trong bảng tạm, lưu bản sao 7 ngày và cập nhật các khóa khớp cùng 36 dòng điểm trong một giao dịch. Bảng tạm hết hạn sau 12 giờ. Chỉ ghi `traffic_forecast`. Khi mất kết nối sau khi gửi tác vụ, kiểm tra trạng thái tác vụ và đối chiếu trước khi quyết định chạy tiếp.

**Ngày mới, tùy chọn.** Sau 08:00 giờ Việt Nam ngày kế tiếp, khi Gold đã đủ, có thể dự báo riêng bằng mô hình đã lưu mà không huấn luyện lại.

```bash
python -m forecasting.predict --date 2026-12-29
```

Lệnh trên chỉ đọc Gold và lưu ba tệp. `--period 29` tương đương. Nếu nhóm quyết định chuyển trang sang đợt mới, thêm `--write-bq` và xác nhận đúng ngày. Lệnh chỉ thêm vào một ngày trống sau 28/12, giữ nguyên bảng điểm. TV4 chọn phiên bản dự báo theo thời gian tạo mới nhất và kỳ đánh giá theo ngày kết thúc mới nhất. Vì vậy biểu đồ có thể chuyển sang ngày mới trong khi bảng điểm vẫn thuộc 23–28/12. Giữ nguyên bản đã chốt cho buổi demo nếu chưa cần đổi kỳ.

## 6. Mã nguồn

| Tệp | Hàm cần xem |
|---|---|
| [config.py](config.py) | Lịch chia tập, danh sách cột, mã mô hình, đường dẫn và `Run` |
| [extract.py](extract.py) | `read_gold`, `split_verified`, `inputs_for_test` |
| [features.py](features.py) | `Window`, `LevelHistory`, `past_links`, `make_features`, `checked_labels`, `build` |
| [train.py](train.py) | `fit_once` chọn số vòng, `refit` chọn trọng số và lưu mô hình |
| [models.py](models.py) | `restore`, `base_score`, `index_prediction` |
| [predict.py](predict.py) | `forecast_days` dùng chung cho kiểm tra và ngày mới |
| [evaluate.py](evaluate.py) | `score`, `summary`, `paired`, `build_table` |
| [validation.py](validation.py) | `verify_daily`, `verify_eval`, `prepare` đối chiếu với bản đã xác minh |
| [storage.py](storage.py) | Ghi Parquet, sao chép tệp và kiểm tra tính toàn vẹn |
| [publish.py](publish.py) | `classify`, `change_sql`, `verify`, `append_day` |
| [test_forecast.py](test_forecast.py) | Kiểm thử ngoại tuyến và thử huấn luyện thu nhỏ |

Mã cũ và cách chạy các kỳ trước được giữ trong lịch sử Git ở commit `834ba3e`. Tránh dùng lệnh ghi của bản cũ cho kỳ 23–28/12.
