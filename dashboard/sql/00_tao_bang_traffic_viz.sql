-- =====================================================================
-- BƯỚC 1: Tạo 4 bảng tổng hợp trong dataset traffic_viz (việc 2 của TV4)
-- Chạy một lần trong BigQuery Studio (project project-1e7fe284-72ce-467c-baf,
-- More → Query settings → Location = us-central1).
--
-- Sau khi chạy xong: bấm SCHEDULE → Repeats: Daily, giờ 08:00 (giờ Việt Nam),
-- vùng us-central1, KHÔNG chọn bảng đích. Từ đó 4 bảng tự cập nhật mỗi sáng.
-- LƯU Ý: lịch nằm trong BigQuery (Scheduled queries) — sửa lịch phải sửa trên
-- BigQuery (Scheduled queries → Refresh traffic_viz — dashboard → Edit), sửa
-- file trong repo không có tác dụng. ĐỪNG đặt lại 5 phút/lần: tốn ~355 GB/ngày.
-- Tổng quét khoảng 1 GB (trong hạn miễn phí 1 TiB/tháng của nhóm).
-- =====================================================================

-- 0. Tạo dataset traffic_viz nếu chưa có (nếu đã có thì bỏ qua, không sao)
CREATE SCHEMA IF NOT EXISTS traffic_viz OPTIONS (location = 'us-central1');

-- 1. Số liệu theo ngày (dashboard trang Tổng quan, Xu hướng)
CREATE OR REPLACE TABLE traffic_viz.daily AS
SELECT date, EXTRACT(DAYOFWEEK FROM date) IN (1, 7) AS cuoi_tuan,
       ROUND(AVG(congestion), 3) AS tac_tb,
       ROUND(AVG(IF(is_peak, congestion, NULL)), 3) AS tac_cao_diem,
       ROUND(COUNTIF(level = 'Tac') / COUNT(*), 3) AS ti_le_tac,
       COUNT(DISTINCT osm_way_id) AS so_tuyen
FROM traffic_gold.way_fused_15min
WHERE date >= '2026-11-05' AND date NOT IN ('2026-11-07', '2026-11-09')
  AND date < CURRENT_DATE('Asia/Ho_Chi_Minh')  -- bỏ ngày hôm nay (chỉ có dữ liệu ban đêm → tụt biểu đồ)
GROUP BY 1, 2;

-- 2. Heatmap thứ × giờ (trang Theo giờ)
CREATE OR REPLACE TABLE traffic_viz.heatmap AS
SELECT EXTRACT(DAYOFWEEK FROM ts_15min AT TIME ZONE 'Asia/Ho_Chi_Minh') AS thu_so,
       ['CN','T2','T3','T4','T5','T6','T7'][OFFSET(EXTRACT(DAYOFWEEK FROM ts_15min AT TIME ZONE 'Asia/Ho_Chi_Minh') - 1)] AS thu,
       EXTRACT(HOUR FROM ts_15min AT TIME ZONE 'Asia/Ho_Chi_Minh') AS gio,
       ROUND(AVG(congestion), 3) AS tac_tb
FROM traffic_gold.way_fused_15min
WHERE date >= '2026-11-05' AND date NOT IN ('2026-11-07', '2026-11-09')
  AND date < CURRENT_DATE('Asia/Ho_Chi_Minh')  -- cùng lý do với bảng daily
GROUP BY 1, 2, 3;

-- 3. Xếp hạng đường tắc giờ cao điểm, 14 ngày gần nhất, ngày thường (trang Top tuyến)
CREATE OR REPLACE TABLE traffic_viz.top_duong AS
SELECT d.name AS ten_duong, ANY_VALUE(d.highway) AS loai_duong,
       ROUND(AVG(f.congestion), 3) AS tac_cao_diem, COUNT(*) AS so_o
FROM traffic_gold.way_fused_15min f
JOIN traffic_silver.dim_osm_way d USING (osm_way_id)
WHERE f.date >= DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 14 DAY)
  AND f.is_peak AND EXTRACT(DAYOFWEEK FROM f.date) NOT IN (1, 7) AND d.name IS NOT NULL
GROUP BY 1 HAVING COUNT(*) > 500;

-- 4. Bản đồ cao điểm sáng (7–9h) và chiều (17–19h), ngày thường 14 ngày gần nhất (trang Bản đồ)
CREATE OR REPLACE TABLE traffic_viz.ban_do_cao_diem AS
SELECT f.osm_way_id, ANY_VALUE(d.name) AS ten_duong,
       ROUND(AVG(IF(EXTRACT(HOUR FROM f.ts_15min AT TIME ZONE 'Asia/Ho_Chi_Minh') BETWEEN 7 AND 8, f.congestion, NULL)), 3) AS tac_sang,
       ROUND(AVG(IF(EXTRACT(HOUR FROM f.ts_15min AT TIME ZONE 'Asia/Ho_Chi_Minh') BETWEEN 17 AND 18, f.congestion, NULL)), 3) AS tac_chieu,
       ANY_VALUE(ST_GEOGFROMGEOJSON(CONCAT('{"type":"LineString","coordinates":', d.coords_json, '}'), make_valid => TRUE)) AS geom
FROM traffic_gold.way_fused_15min f
JOIN traffic_silver.dim_osm_way d USING (osm_way_id)
WHERE f.date >= DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 14 DAY) AND EXTRACT(DAYOFWEEK FROM f.date) NOT IN (1, 7)
GROUP BY 1;
