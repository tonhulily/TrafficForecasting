# TV4 · Cập nhật trang Dự báo bằng Final_22

**TV1 đã kiểm tra BigQuery ngày 29/12/2026.** Kỳ dự báo theo ngày gốc là 23–28/12/2026. TV4 cần xuất lại dữ liệu trên máy phục vụ dashboard rồi kiểm tra giao diện. Không cần chạy lại mô hình hoặc nạp lại BigQuery.

## 1. Xuất dữ liệu

Mở Terminal tại thư mục gốc `TrafficForecasting` trên máy chạy dashboard. Dùng môi trường Python và tài khoản có quyền truy vấn của TV4.

```bash
.venv/bin/python dashboard/export_bigquery.py --dubao
```

Kiểm tra log có cả hai kết quả thành công cho dữ liệu tuyến và bảng điểm. Nếu một truy vấn báo `LỖI` hoặc `TRỐNG`, chương trình có thể giữ lại CSV cũ. Kiểm tra cả hai trước khi dùng để demo. Nếu phục vụ trên máy khác, đồng bộ đủ các tệp sang đúng thư mục của máy đó.

| Tệp trong dashboard/data | Công dụng |
|---|---|
| `du_bao_ds.csv` | Danh sách tên đường và mã tệp |
| `du_bao/<id>.csv` | Chuỗi thực tế và dự báo của một tên đường |
| `danh_gia.csv` | Kết quả đánh giá của TV1 trên toàn bộ tập chấm |

Tải lại trang Dự báo, bỏ qua bộ nhớ đệm nếu cần. Kiểm tra nhãn “Dữ liệu mẫu” đã biến mất, có thể đổi tuyến, chọn ngày và chuyển giữa 15, 30, 60 phút. Không đưa CSV thật, tệp xác thực hoặc khóa dịch vụ lên Git.

## 2. Phiên bản và nguồn dữ liệu

| Thuộc tính | Giá trị |
|---|---|
| Project và vùng truy vấn | `project-1e7fe284-72ce-467c-baf` · `us-central1` |
| Phiên bản đã xác minh | `tv1_final22_23_28_v1_ea01ae63131c` |
| Thời điểm tạo trên BigQuery | `2026-12-29 09:47:59.301340 UTC`, tức 16:47:59 tại Việt Nam |
| Dự báo | `traffic_forecast.predictions` |
| Đánh giá | `traffic_forecast.evaluation` |
| Quan sát sạch cho biểu đồ | `traffic_gold.way_fused_15min` |
| Tên và loại đường | `traffic_silver.dim_osm_way` |
| Múi giờ | `Asia/Ho_Chi_Minh` |

TV1 đã xác nhận đủ **8.398.056 dòng dự báo**, **18 nhóm** ngày × tầm, **0 khóa trùng** và **36 dòng đánh giá**. Kiểm tra này xác nhận dữ liệu trên BigQuery. Việc xuất CSV và hiển thị trên máy demo cần được kiểm tra riêng.

## 3. Kiểm tra nhanh khi nghi ngờ dữ liệu cũ

Truy vấn chỉ đọc dưới đây chạy trong đúng project và vùng ở mục 2. Kết quả mong đợi là sáu ngày, mỗi ngày một phiên bản đúng như trên. Ba cột số lượng ứng với ba tầm phải bằng nhau trên từng ngày.

```sql
SELECT date, model_version,
       COUNTIF(horizon_min = 15) AS h15,
       COUNTIF(horizon_min = 30) AS h30,
       COUNTIF(horizon_min = 60) AS h60,
       MAX(created_at) AS tao_luc
FROM `project-1e7fe284-72ce-467c-baf.traffic_forecast.predictions`
WHERE date BETWEEN DATE '2026-12-23' AND DATE '2026-12-28'
GROUP BY date, model_version
ORDER BY date, model_version
```

| Ngày gốc | 23/12 | 24/12 | 25/12 | 26/12 | 27/12 | 28/12 |
|---|---:|---:|---:|---:|---:|---:|
| Dòng mỗi tầm | 466.499 | 467.798 | 467.438 | 466.466 | 464.336 | 466.815 |

Nếu kết quả sai phiên bản, gửi TV1 tên phiên bản, ngày, tầm và log xuất CSV. Giữ nguyên hai bảng.

## 4. Đối chiếu bảng đánh giá

[Truy vấn 10_danh_gia.sql](../dashboard/sql/10_danh_gia.sql) chọn kỳ có `eval_end` lớn nhất của `final_index` và lấy dòng mới nhất theo `created_at` cho từng tổ hợp. Bảng đánh giá không có cột `model_version`. Kiểm tra `eval_start = 2026-12-23` và `eval_end = 2026-12-28`.

Có 36 tổ hợp từ hai cấp `doan`, `duong`, hai phạm vi `cả ngày`, `giờ cao điểm`, ba tầm và ba phương pháp `final_index`, `giu_nguyen_hien_tai`, `trung_binh_lich_su`. Các tỷ lệ nằm trong [0, 1]. Khi hiển thị phần trăm, chỉ nhân 100 một lần.

| Tầm | Lượt chấm theo đoạn × chiều | MAE mô hình | MAE giữ nguyên | MAE lịch sử | Đúng mức theo đoạn × chiều | MAE theo tên đường | Đúng mức theo tên đường |
|---|---:|---:|---:|---:|---:|---:|---:|
| 15 phút | 2.122.323 | 0,054127 | 0,064754 | 0,065928 | 78,32% | 0,039540 | 84,07% |
| 30 phút | 2.707.902 | 0,051521 | 0,068709 | 0,058676 | 80,16% | 0,037997 | 85,38% |
| 60 phút | 2.664.359 | 0,052680 | 0,077778 | 0,058862 | 79,78% | 0,039032 | 85,00% |

Bảng trên là kết quả **cả ngày**. SQL xuất CSV làm tròn MAE đến bốn chữ số thập phân. Với `doan` và `final_index`, ba giá trị trong CSV lần lượt là **0,0541 · 0,0515 · 0,0527**. Độ đúng gộp theo số lượt hợp lệ là 79,50% theo đoạn × chiều và 84,87% theo tên đường. Không lấy trung bình đơn giản ba tỷ lệ.

`trung_dung_muc` đo tỷ lệ trùng một trong bốn mức. `bat_duoc_ca_tac` đo số ca Tắc được phát hiện trên tổng ca Tắc thực tế. `bao_tac_la_dung` đo số cảnh báo đúng trên tổng cảnh báo Tắc. Nếu một tuyến không có ca Tắc, hiển thị dấu gạch ngang cho tỷ lệ phát hiện. Các thẻ của một tuyến có thể khác bảng toàn mạng lưới.

## 5. Đối chiếu biểu đồ theo tuyến

[Truy vấn 09_du_bao.sql](../dashboard/sql/09_du_bao.sql) chọn phiên bản có thời điểm tạo mới nhất. Trục thời gian là `target_ts`, trong khi `date` của bảng dự báo là ngày Việt Nam của `forecast_ts`. Ví dụ điểm 08:00 ở tầm 30 phút ứng với mốc gốc 07:30. Dự báo cuối ngày 28/12 có thể xuất hiện đầu ngày 29/12 nếu đã có quan sát. Bảng điểm chỉ chấm các đích đến hết 28/12.

- Ghép theo `osm_way_id`, `direction` và `target_ts = ts_15min`. Chỉ dùng quan sát có `imputed_share = 0` và chỉ số khác NULL.
- Bỏ tên đường trống, lấy trung bình dự báo và thực tế trên cùng các đoạn khớp theo tên đường và mốc đích. Lấy trung bình trước khi phân mức. Các mốc thiếu quan sát không được tự điền 0.
- Thoáng dưới 0,2. Đông từ 0,2 đến dưới 0,4. Ùn từ 0,4 đến dưới 0,6. Tắc từ 0,6 trở lên.
- Nếu TV1 nạp ngày mới sau đợt 23–28/12, biểu đồ có thể chuyển phiên bản trước bảng đánh giá. Đối chiếu lại hai kỳ trước khi demo. Kết quả đang trình bày là đánh giá hồi cứu.

[Quay lại hướng dẫn của TV1](README.md)
