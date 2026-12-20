# Việc cần làm tiếp

## 1. Đã làm được

| Phần | Tình trạng |
|---|---|
| 4 bảng tổng hợp trong `traffic_viz` | Xong, số liệu khớp với gold. Tự cập nhật 08:00 mỗi sáng |
| Trang 1–5 (Tổng quan, Theo giờ, Top tuyến, Bản đồ, So sánh nguồn) | Chạy được, dữ liệu thật |
| Trang 6 "Hiện tại" | Hiển thị được, nhưng dữ liệu đứng ở 23:30 ngày 13/12 |
| Script xuất dữ liệu `export_bigquery.py` | Có, chưa đặt lịch |
| Thống kê cho báo cáo + 5 biểu đồ | Có, cần sửa vài số (mục 3) |
| 2 bản đồ cao điểm sáng, chiều 300 dpi | Xong |
| Bản Looker Studio | **Chưa có link trong repo** |
| Trang 7 "Dự báo" | **Chưa có** |

## 2. Dashboard: chỗ chưa đúng và cách sửa

**a) Biểu đồ Tổng quan tụt xuống 0,07 ở ngày cuối**
- **Vì sao:** ngày hiện tại mới có dữ liệu ban đêm (đến khoảng 06:15) nhưng vẫn được tính như một ngày đủ.
- **Cách sửa:** ở bảng `daily` trong `00_tao_bang_traffic_viz.sql`, đổi dòng lọc thành:
  ```sql
  WHERE date >= '2026-11-05' AND date NOT IN ('2026-11-07', '2026-11-09')
    AND date < CURRENT_DATE('Asia/Ho_Chi_Minh')
  ```
- **Nhớ sửa cả trên BigQuery:** *Scheduled queries* → `Refresh traffic_viz — dashboard` → Edit. Lịch giữ một bản SQL riêng, chỉ sửa file trong repo thì không có tác dụng.

**b) Màu trên bản đồ không khớp chú thích (trang 4 và 6)**
- **Vì sao:** chú thích ghi 4 màu cho 4 mức, nhưng đường lại tô màu chuyển dần. Ví dụ 0,35 thuộc mức "Đông" (vàng) mà hiện gần như cam.
- **Cách sửa:** trong `app.js`, hàm `drawMap` và `drawLive`, đổi `scaleColor(v)` thành `levelOf(v).color`. Giữ nguyên `scaleColor` cho heatmap trang 2.

**c) Thiếu `live.csv` thì cả dashboard bị chặn**
- **Vì sao:** code định bỏ qua khi thiếu file này, nhưng đang so `"live"` với tên `"live.csv"` nên không khớp.
- **Cách sửa:** trong `app.js`, đổi thành `const OPTIONAL_FILES = new Set(["live.csv"]);`

**d) Lịch cập nhật `traffic_viz`**
- Đã đổi từ 5 phút một lần sang **08:00 mỗi ngày**. **Đừng đặt lại 5 phút:** tốn khoảng 355 GB mỗi ngày, trong khi gold chỉ có dữ liệu mới một lần mỗi sáng.

**e) README và giờ chạy script**

| Đang ghi | Sửa thành |
|---|---|
| "Dashboard đang chạy dữ liệu DEMO" | Đang dùng dữ liệu thật |
| Đặt lịch 05:00 (README và `00_tao_bang_traffic_viz.sql`) | 08:00 |
| Xuất file tĩnh lúc 06:30 | 08:15, sau khi `traffic_viz` cập nhật xong |
| `traffic_live` nạp mỗi giờ, phút 37 | Cập nhật sau mỗi lượt crawl, trễ khoảng 1 phút |
| Xuất live mỗi 5 phút, "quét vài MB" | 15 phút một lần. Mỗi lần quét khoảng 27 MB, dùng câu SQL ở mục 4b còn khoảng 18 MB |

## 3. Báo cáo `THONG_KE_BAO_CAO.md`: số chưa chính xác

Sửa trong `thong_ke_bao_cao.py` rồi chạy lại.

| Mục | Đang ghi | Vấn đề | Sửa thành |
|---|---|---|---|
| 2 | 7–9h và 17–19h "khớp định nghĩa `is_peak`" | `is_peak` là 06:30–09:30 và 16:30–19:30 | Ghi đúng giờ, hoặc nói rõ 7–9h và 17–19h là khung riêng của bảng này |
| 6 | Hai nguồn "rất sát nhau", tương quan 0,992 | Đó là tương quan của 24 số trung bình theo giờ, không phải của từng ô | Tương quan từng ô: **0,705** (ban ngày 0,714, từ 0–5h 0,282), lệch trung bình 0,125 |
| 6 | Ban đêm lệch "do mẫu đo thưa" | Chưa có căn cứ | Chỉ nêu hiện tượng: ban đêm HERE báo khoảng 0,17 còn TomTom khoảng 0,01 |
| 7 | Cao điểm sáng 0,250, chiều 0,317 | Bản đồ là ngày thường, số này gồm cả cuối tuần | Khoảng **0,266** và **0,327** (14 ngày gần nhất, tính ngày 16/12) |
| Cả file | Ghi cứng ngày `2026-12-12` và "nạp ~04:00" | Chạy lại với dữ liệu mới sẽ bỏ sót ngày | Tự lấy ngày cuối từ dữ liệu; batch chạy lúc 07:00 |

**SQL lấy lại số cho mục 6:**
```sql
SELECT IF(EXTRACT(HOUR FROM ts_5min AT TIME ZONE 'Asia/Ho_Chi_Minh') < 6, 'Đêm 0-5h', 'Ngày 6-23h') AS khung,
       ROUND(CORR(congestion_tomtom, congestion_here_adj), 3) AS tuong_quan,
       ROUND(AVG(ABS(congestion_tomtom - congestion_here_adj)), 3) AS lech_tb
FROM traffic_gold.way_fused_5min
WHERE date BETWEEN '2026-12-09' AND '2026-12-15' AND n_sources = 2
GROUP BY ROLLUP (1);                                   -- dòng khung trống là cả ngày
```

**SQL lấy lại số cho mục 7:**
```sql
SELECT ROUND(AVG(IF(gio IN (7, 8), congestion, NULL)), 3) AS sang,
       ROUND(AVG(IF(gio IN (17, 18), congestion, NULL)), 3) AS chieu
FROM (SELECT congestion, EXTRACT(HOUR FROM ts_15min AT TIME ZONE 'Asia/Ho_Chi_Minh') AS gio
      FROM traffic_gold.way_fused_15min
      WHERE date >= DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 14 DAY)
        AND EXTRACT(DAYOFWEEK FROM date) NOT IN (1, 7));
```

## 4. Phần còn thiếu cần bổ sung

**a) Bản Looker Studio** (bản chính thức để nộp). Nối 4 trang đầu với 4 bảng `traffic_viz`, trang 5 dùng `05_so_sanh_nguon.sql`, trang 6 dùng câu SQL bên dưới. Xong thì gửi link quyền xem cho nhóm.

**b) Trang "Hiện tại" tự cập nhật.** Chọn một trong hai:
- **Looker Studio:** nối thẳng câu SQL dưới đây, chọn *Data freshness* 15 phút.
- **Bản HTML:** đặt lịch chạy `export_bigquery.py --live` 15 phút một lần trên máy đang mở dashboard.

Thay `06_live.sql` bằng câu này. Câu này quét ít hơn:
```sql
SELECT f.osm_way_id, ANY_VALUE(f.road_name) AS ten_duong,
       ROUND(MAX(f.congestion_fused), 3) AS congestion,
       FORMAT_TIMESTAMP('%d/%m %H:%M', MAX(f.ts_5min), 'Asia/Ho_Chi_Minh') AS luc,
       ANY_VALUE(ST_ASTEXT(ST_GEOGFROMGEOJSON(
         CONCAT('{"type":"LineString","coordinates":', d.coords_json, '}'), make_valid => TRUE))) AS wkt
FROM traffic_live.way_live_5min f
JOIN traffic_silver.dim_osm_way d USING (osm_way_id)
WHERE f.ts_5min = (SELECT MAX(ts_5min) FROM traffic_live.way_live_5min
                   WHERE ts_5min >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 2 HOUR))
GROUP BY 1;
```
Trong Looker Studio, bỏ `ST_ASTEXT(...)` để cột hình đường vẽ được trên Google Maps.

**c) Cảnh báo dữ liệu cũ.** Nếu mốc mới nhất cũ hơn 45 phút thì hiện dòng "Dữ liệu chưa cập nhật" trên trang 6.

**d) Biểu đồ tỉ lệ 4 mức.** Đã xuất `ti_le_4_muc.csv` nhưng chưa trang nào dùng. Thêm biểu đồ cột chồng theo ngày vào trang Tổng quan.

## 5. Trang 7 "Dự báo": làm sườn trước, không cần chờ TV1

Dựng trang bằng dữ liệu mẫu trước. Khi TV1 có bảng `traffic_forecast.predictions` thì chỉ thay nguồn. Các cột đã chốt:

| Cột | Ý nghĩa |
|---|---|
| `forecast_ts` | Lúc đưa ra dự báo (UTC) |
| `target_ts` | Giờ được dự báo (UTC) |
| `horizon_min` | 15, 30 hoặc 60 |
| `osm_way_id`, `direction` | Tuyến và chiều |
| `congestion_pred` | Chỉ số tắc dự báo, 0–1 |

**Trang cần có:**
1. Ô chọn tên đường, ngày, và tầm dự báo 15/30/60 phút.
2. Biểu đồ đường gồm hai nét: **thực tế** và **dự báo**.
3. Bảng sai số: mô hình so với hai cách đoán đơn giản, lấy từ `traffic_forecast.evaluation` của TV1.
4. Nhãn **"Dữ liệu mẫu"** khi chưa có bảng thật.

**File mẫu** dùng đúng các cột: `ten_duong, ngay, gio, horizon_min, thuc_te, du_bao`. Khi TV1 xong thì thay bằng kết quả câu này, nhớ đổi khoảng ngày:
```sql
WITH thuc_te AS (
  SELECT osm_way_id, direction, ts_15min, congestion FROM traffic_gold.way_fused_15min
  WHERE date BETWEEN '2026-12-12' AND '2026-12-19')    -- thêm 1 ngày cho dự báo qua nửa đêm
SELECT d.name AS ten_duong, DATE(p.target_ts, 'Asia/Ho_Chi_Minh') AS ngay,
       FORMAT_TIMESTAMP('%H:%M', p.target_ts, 'Asia/Ho_Chi_Minh') AS gio, p.horizon_min,
       ROUND(AVG(t.congestion), 3) AS thuc_te, ROUND(AVG(p.congestion_pred), 3) AS du_bao
FROM traffic_forecast.predictions p
JOIN thuc_te t ON t.osm_way_id = p.osm_way_id AND t.direction = p.direction AND t.ts_15min = p.target_ts
JOIN traffic_silver.dim_osm_way d ON d.osm_way_id = p.osm_way_id
WHERE p.date BETWEEN '2026-12-12' AND '2026-12-18' AND d.name IS NOT NULL
GROUP BY 1, 2, 3, 4;
```

## 6. Thứ tự làm

| # | Việc | Mục |
|---|---|---|
| 1 | Sửa lỗi dashboard | 2 |
| 2 | Bản Looker Studio, trang "Hiện tại" tự cập nhật | 4a, 4b |
| 3 | Sườn trang 7 bằng dữ liệu mẫu | 5 |
| 4 | Sửa số liệu báo cáo | 3 |
| 5 | Cảnh báo dữ liệu cũ, biểu đồ 4 mức | 4c, 4d |
| 6 | Nối dữ liệu dự báo thật khi TV1 báo xong | 5 |
