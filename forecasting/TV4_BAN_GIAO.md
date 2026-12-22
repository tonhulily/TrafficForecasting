# TV4 · Nối trang dự báo giao thông với BigQuery

**TV1 → TV4 · Đã đối chiếu BigQuery ngày 22/12/2026**

**TV4 có thể nối dữ liệu thật cho trang Dự báo.** TV1 đã nạp và đối chiếu kết quả ngày 09 và 11–15/12/2026. Ngày 10/12 có sự cố API. Kỳ kiểm chứng 16–22/12 sẽ được công bố riêng khi đủ dữ liệu.

1. Chạy truy vấn ở mục 1 bằng tài khoản TV4 để kiểm tra quyền đọc và số liệu.
2. Dùng **mục 5** để xuất đúng sáu cột cho trang 7. Truy vấn mặc định trong repo dùng khoảng ngày trượt, có thể bỏ sót dữ liệu đã nạp.
3. Kiểm tra trang Dự báo hiển thị đủ ba tầm trước khi gỡ nhãn dữ liệu mẫu. Báo lại TV1 kết quả kiểm tra hoặc tên bảng gặp lỗi quyền truy cập.

| Cấu hình | Giá trị |
|---|---|
| Project | `project-1e7fe284-72ce-467c-baf` |
| Vùng xử lý truy vấn | `us-central1` |
| Dự báo do TV1 xuất | `traffic_forecast.predictions` |
| Điểm đánh giá do TV1 xuất | `traffic_forecast.evaluation` |
| Thực tế tại thời điểm đích | `traffic_gold.way_fused_15min` |
| Tên đường tại thời điểm gốc | `traffic_gold.features_15min` |
| Múi giờ hiển thị | `Asia/Ho_Chi_Minh` |

TV4 cần quyền chạy truy vấn và đọc các bảng liên quan. Chạy truy vấn từ công cụ BI hoặc dịch vụ phía máy chủ. Không đưa khóa tài khoản dịch vụ vào JavaScript của trình duyệt.

## 1. Xác nhận lần nạp

Lần kiểm tra trên BigQuery cho kết quả **8.380.356 dự báo, 18 tổ hợp ngày × tầm, 0 khóa trùng, 0 dòng vi phạm điều kiện và 36 dòng đánh giá khớp báo cáo Final**. Kiểm tra này bao gồm số lượng, phiên bản, thời gian, khóa, miền giá trị và chỉ số tổng hợp. TV4 vẫn cần xác nhận quyền truy cập và phép nối trên dashboard.

| Tầm | Số dự báo | Lượt có nhãn hợp lệ theo đoạn × chiều | MAE đoạn × chiều | Đúng mức theo đoạn × chiều | Đúng mức theo tên đường |
|---|---:|---:|---:|---:|---:|
| 15 phút | 2.799.308 | 2.121.727 | 0,05480 | 78,03% | 83,67% |
| 30 phút | 2.793.471 | 2.701.507 | 0,05231 | 79,87% | 85,03% |
| 60 phút | 2.787.577 | 2.651.816 | 0,05421 | 79,24% | 84,44% |

Chỉ số trong bảng thuộc `final_index` trên cả ngày. Mỗi tầm được chấm trên tập có nhãn hợp lệ riêng. Kết quả hiển thị trên biểu đồ có thể dùng ít dòng hơn vì cần ghép được tên đường và số thực tế ở mốc đích.

Chạy truy vấn dưới đây ở `us-central1`. Kết quả của kỳ sáu ngày cần có 18 dòng, mỗi dòng ứng với một ngày gốc và một tầm dự báo.

```sql
SELECT `date`, horizon_min, model_version, COUNT(*) AS so_dong,
       MIN(congestion_pred) AS min_pred, MAX(congestion_pred) AS max_pred,
       MAX(created_at) AS tao_luc
FROM `project-1e7fe284-72ce-467c-baf.traffic_forecast.predictions`
WHERE `date` BETWEEN DATE '2026-12-09' AND DATE '2026-12-15'
  AND `date` != DATE '2026-12-10'
  AND model_version = 'tv1_6d_excl_20261210_v1_21209c3ca1d2'
GROUP BY 1, 2, 3
ORDER BY 1, 2, 3;
```

| Giai đoạn theo ngày Việt Nam | Tình trạng và lịch dự kiến | Giá trị `model_version` |
|---|---|---|
| 09, 11–15/12 | Đã xác nhận 18 tổ hợp và 8.380.356 dự báo | `tv1_6d_excl_20261210_v1_21209c3ca1d2` |
| 16–22/12 | 21 tổ hợp sau khi kiểm chứng đủ tuần, sớm nhất sáng 23/12 | `tv1_16_22_holdout_dec10_v1_21209c3ca1d2` |
| 23–28/12 | 18 tổ hợp, cập nhật thủ công sáng 29/12 | `tv1_refresh_dec_v1_21209c3ca1d2` |
| 29/12 | 3 tổ hợp, tùy chọn sáng 30/12 | `tv1_refresh_dec_v1_21209c3ca1d2` |

Loại ngày 10/12/2026 do sự cố API, cả khi đó là giờ gốc hoặc giờ đích. Nếu kho còn dữ liệu cũ, lọc đúng phiên bản mỗi giai đoạn. Các lần chạy dùng cùng bộ tham số đã chốt. Lọc ngày bằng `date` để tận dụng phân vùng. Cho phép chọn ngày gần nhất đã có đủ ba tầm, không mặc định ngày hiện tại.

## 2. Trường dữ liệu và thời gian

Mỗi dòng dự báo có khóa duy nhất `(osm_way_id, direction, forecast_ts, horizon_min)`. Giữ cả mã đoạn và chiều khi nối. Tên đường có thể trống, trùng tên hoặc có nhiều đoạn.

| Trường | Kiểu | Cách sử dụng |
|---|---|---|
| `date` | DATE | Ngày Việt Nam của mốc gốc, dùng lọc phân vùng |
| `forecast_ts` | TIMESTAMP | Mốc đầu ô quan sát 15 phút, lưu theo UTC |
| `target_ts` | TIMESTAMP | Mốc cần so thực tế, bằng mốc gốc cộng tầm dự báo |
| `horizon_min` | INT64 | 15, 30 hoặc 60. Chỉ hiển thị một tầm trên mỗi lớp bản đồ |
| `osm_way_id` | INT64 | Mã đoạn OSM, có thể chuyển sang chuỗi khi truyền qua JSON |
| `direction` | INT64 | Chiều quan sát, giữ nguyên mã nguồn |
| `congestion_pred` | FLOAT64 | Dự báo liên tục của `final_index` trong [0, 1] |
| `model_version` | STRING | Phiên bản đợt dự báo |
| `created_at` | TIMESTAMP | Giờ tạo tệp kết quả, dùng để kiểm tra lần cập nhật |

Ví dụ, khi chọn ô 07:30 và tầm 30 phút, hiển thị dự báo cho 08:00. Nối với thực tế 08:00. Mô hình sử dụng quan sát đến hết ô 07:30–07:45. Ghi trên giao diện **Mốc quan sát**, **Tầm dự báo**, **Mốc đích**. Đây là dự báo hồi cứu theo các ô thời gian, chưa đo độ trễ cung cấp dữ liệu trực tiếp.

## 3. Lấy dữ liệu một lớp bản đồ

Ví dụ lấy mốc 07:30 ngày 11/12 theo giờ Việt Nam với tầm 30 phút. Mốc đích là 08:00. Khi TV1 xác nhận đã nạp tuần tiếp theo, đổi cả ngày mẫu và phiên bản theo mục 1.

```sql
DECLARE d DATE DEFAULT DATE '2026-12-11';
DECLARE moc TIMESTAMP DEFAULT TIMESTAMP(DATETIME(d, TIME '07:30:00'), 'Asia/Ho_Chi_Minh');
DECLARE tam INT64 DEFAULT 30;
DECLARE ver STRING DEFAULT 'tv1_6d_excl_20261210_v1_21209c3ca1d2';

WITH p AS (
  SELECT *
  FROM `project-1e7fe284-72ce-467c-baf.traffic_forecast.predictions`
  WHERE `date` = d AND forecast_ts = moc AND horizon_min = tam AND model_version = ver
    AND `date` != DATE '2026-12-10'
    AND DATE(target_ts, 'Asia/Ho_Chi_Minh') != DATE '2026-12-10'
), duong AS (
  SELECT osm_way_id, direction, ts_15min, NULLIF(TRIM(road_name), '') AS road_name
  FROM `project-1e7fe284-72ce-467c-baf.traffic_gold.features_15min`
  WHERE `date` = d AND ts_15min = moc AND imputed_share = 0
), thuc_te AS (
  SELECT osm_way_id, direction, ts_15min, congestion
  FROM `project-1e7fe284-72ce-467c-baf.traffic_gold.way_fused_15min`
  WHERE `date` BETWEEN d AND DATE_ADD(d, INTERVAL 1 DAY)
    AND ts_15min = TIMESTAMP_ADD(moc, INTERVAL tam MINUTE)
    AND imputed_share = 0
)
SELECT p.osm_way_id, p.direction, b.road_name, p.horizon_min,
       DATETIME(p.forecast_ts, 'Asia/Ho_Chi_Minh') AS gio_goc_vn,
       DATETIME(p.target_ts, 'Asia/Ho_Chi_Minh') AS gio_dich_vn,
       p.congestion_pred, a.congestion AS congestion_actual,
       ABS(p.congestion_pred - a.congestion) AS sai_so_tuyet_doi,
       CASE WHEN p.congestion_pred < 0.2 THEN 'Thoáng'
            WHEN p.congestion_pred < 0.4 THEN 'Đông'
            WHEN p.congestion_pred < 0.6 THEN 'Ùn'
            ELSE 'Tắc' END AS muc_du_bao
FROM p
LEFT JOIN duong AS b
  ON p.osm_way_id = b.osm_way_id AND p.direction = b.direction
 AND p.forecast_ts = b.ts_15min
LEFT JOIN thuc_te AS a
  ON p.osm_way_id = a.osm_way_id AND p.direction = a.direction
 AND p.target_ts = a.ts_15min;
```

- Dùng `LEFT JOIN` để giữ dự báo chưa có số thực tế. Nếu giá trị thực tế trống, hiển thị **Chưa có dữ liệu**. Không đổi NULL thành 0. Nếu số dòng tăng sau khi nối, kiểm tra trùng khóa ở Gold.
- Khi mốc đích qua nửa đêm, thực tế thuộc phân vùng ngày kế tiếp. Tránh cộng thêm bảy tiếng nếu đã chuyển sang giờ Việt Nam trong SQL.
- Mức Thoáng dưới 0,2. Đông từ 0,2 đến dưới 0,4. Ùn từ 0,4 đến dưới 0,6. Tắc từ 0,6 trở lên. Chia mức trước khi làm tròn hiển thị.
- Với cả đường, nhóm theo tên đã bỏ khoảng trắng hai đầu, cùng mốc và cùng tầm. Lấy trung bình chỉ số các dòng đoạn × chiều rồi mới chia mức. Bỏ tên trống khi gộp. Nên hiện thêm số đoạn hoặc chiều dự báo Tắc để người xem thấy điểm nghẽn cục bộ. Muốn khớp đánh giá thì chỉ so trên cùng các dòng có đích hợp lệ của từng tầm.

## 4. Lấy điểm đánh giá chính thức

```sql
SELECT eval_start, eval_end, granularity, model, horizon_min, scope, n,
       ROUND(mae, 5) AS mae, ROUND(rmse, 5) AS rmse,
       ROUND(100 * trung_dung_muc, 2) AS dung_muc_pct,
       ROUND(100 * bat_duoc_ca_tac, 2) AS recall_tac_pct,
       ROUND(100 * bao_tac_la_dung, 2) AS precision_tac_pct
FROM `project-1e7fe284-72ce-467c-baf.traffic_forecast.evaluation`
WHERE eval_start = DATE '2026-12-09' AND eval_end = DATE '2026-12-15'
  AND model IN ('final_index', 'giu_nguyen_hien_tai', 'trung_binh_lich_su')
ORDER BY granularity, scope, horizon_min, model;
```

- Mỗi kỳ có 36 dòng, gồm `doan` và `duong`, ba mô hình, ba tầm, hai phạm vi `cả ngày` và `giờ cao điểm`. Giờ cao điểm đã nằm trong cả ngày. Kỳ 09–15/12 chỉ gồm sáu ngày hợp lệ, kỳ 16–22/12 dự kiến đủ bảy ngày. Hai đợt cập nhật cuối tháng chỉ bổ sung dự báo.
- Các tỷ lệ lưu từ 0 đến 1. Nếu dùng kiểu Percentage trong công cụ BI thì giữ cột gốc và không nhân 100 lần nữa. Khi gộp độ đúng nhiều tầm, dùng `SUM(n * trung_dung_muc) / SUM(n)` trên một mức gộp, một mô hình, một phạm vi, một kỳ. Recall và precision cần đúng mẫu số riêng, nên hiển thị theo từng tầm.
- Đối chiếu sáu ngày của `final_index` trên 7.475.050 lượt đoạn và chiều có nhãn hợp lệ. MAE gộp 0,05369, độ đúng 79,12% theo đoạn và 84,44% theo tên đường. Con số 79,70% thuộc bộ phân loại riêng `final_class`. Dự báo xuất cho TV4 dùng `final_index`. Không gắn 79,70% cho lớp bản đồ này.
- Nếu dùng dữ liệu của tuần 16–22/12, thay hai ngày trong truy vấn. Hiển thị kết quả tuần đó khi đã có đủ bảng của lần chạy mới.

## 5. Xuất CSV cho trang 7 của dashboard

Trang [Dự báo](https://github.com/tonhulily/TrafficForecasting/blob/main/dashboard/index.html) đọc `dashboard/data/du_bao.csv`. Truy vấn [09_du_bao.sql](https://github.com/tonhulily/TrafficForecasting/blob/main/dashboard/sql/09_du_bao.sql) hiện lấy ngày gốc từ hôm nay trừ 8 ngày đến hôm qua. Ví dụ nếu chạy ngày 22/12, chỉ 14 và 15/12 thuộc bộ sáu ngày nằm trong khoảng này. Bộ lọc đó cũng có thể lấy nhầm dự báo cũ.

Để xem đủ sáu ngày đã nạp, chạy truy vấn sau trong BigQuery ở `us-central1`. Xuất CSV có tiêu đề, giữ đúng sáu cột. Nếu kết quả quá lớn để tải trực tiếp, TV4 có thể dùng truy vấn này trong **bản làm việc riêng** của `dashboard/sql/09_du_bao.sql` rồi chạy `.venv/bin/python dashboard/export_bigquery.py --dubao` tại gốc repo.

```sql
WITH p AS (
  SELECT osm_way_id, direction, target_ts, horizon_min, congestion_pred
  FROM `project-1e7fe284-72ce-467c-baf.traffic_forecast.predictions`
  WHERE `date` BETWEEN DATE '2026-12-09' AND DATE '2026-12-15'
    AND `date` <> DATE '2026-12-10'
    AND DATE(target_ts, 'Asia/Ho_Chi_Minh') <> DATE '2026-12-10'
    AND model_version = 'tv1_6d_excl_20261210_v1_21209c3ca1d2'
), t AS (
  SELECT osm_way_id, direction, ts_15min, congestion
  FROM `project-1e7fe284-72ce-467c-baf.traffic_gold.way_fused_15min`
  WHERE `date` BETWEEN DATE '2026-12-09' AND DATE '2026-12-16'
    AND `date` <> DATE '2026-12-10'
    AND imputed_share = 0 AND congestion IS NOT NULL
)
SELECT TRIM(d.name) AS ten_duong,
       DATE(p.target_ts, 'Asia/Ho_Chi_Minh') AS ngay,
       FORMAT_TIMESTAMP('%H:%M', p.target_ts, 'Asia/Ho_Chi_Minh') AS gio,
       p.horizon_min,
       ROUND(AVG(t.congestion), 3) AS thuc_te,
       ROUND(AVG(p.congestion_pred), 3) AS du_bao
FROM p
JOIN t ON t.osm_way_id = p.osm_way_id AND t.direction = p.direction
      AND t.ts_15min = p.target_ts
JOIN `project-1e7fe284-72ce-467c-baf.traffic_silver.dim_osm_way` AS d
  ON d.osm_way_id = p.osm_way_id
WHERE NULLIF(TRIM(d.name), '') IS NOT NULL
GROUP BY 1, 2, 3, 4
ORDER BY 1, 2, 3, 4;
```

- TV4 cần thêm quyền đọc `traffic_silver.dim_osm_way`. Biểu đồ so sánh chỉ giữ các cặp có số thực tế hợp lệ. Cột `ngay` và `gio` là giờ đích, nên một số mốc có thể sang sáng 16/12. Dùng bảng ở mục 4 để báo cáo điểm chính thức.
- Với tuần 16–22/12, đổi khoảng ngày của `p` thành 16–22/12, của `t` thành 16–23/12 và đổi `model_version` theo mục 1.
- Sao lưu tệp mẫu, thay `dashboard/data/du_bao.csv` bằng kết quả đã kiểm tra và tải lại trang. Khi truy vấn lỗi hoặc rỗng, [export_bigquery.py](https://github.com/tonhulily/TrafficForecasting/blob/main/dashboard/export_bigquery.py) giữ nguyên tệp trước đó. Kiểm tra ngày và cả ba tầm trong CSV trước khi gỡ nhãn **Dữ liệu mẫu** (`dubao-badge`) ở `dashboard/index.html`. Không đưa CSV thật lên GitHub.

## 6. Trước khi trình bày

- Kiểm tra mỗi đoạn có một dòng cho từng chiều, mốc và tầm được chọn. Mở thử một mốc buổi sáng, một mốc ban đêm và một mốc sang ngày mới.
- Chuyển đổi giữa 15, 30 và 60 phút. Xác nhận giờ đích, thực tế và màu thay đổi tương ứng.
- Hiện ngày dữ liệu gần nhất theo `date` và thời điểm tạo theo `created_at`. Sau khi TV1 báo đã nạp ngày 28/12, làm mới nguồn dữ liệu của dashboard.
