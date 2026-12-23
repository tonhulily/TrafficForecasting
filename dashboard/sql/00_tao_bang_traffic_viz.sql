-- =====================================================================
-- BƯỚC 1: Tạo 7 bảng tổng hợp trong dataset traffic_viz (việc 2 của TV4)
-- Chạy một lần trong BigQuery Studio (project project-1e7fe284-72ce-467c-baf,
-- More → Query settings → Location = us-central1).
--
-- Sau khi chạy xong: bấm SCHEDULE → Repeats: Daily, giờ 08:00 (giờ Việt Nam),
-- vùng us-central1, KHÔNG chọn bảng đích. Từ đó 7 bảng tự cập nhật mỗi sáng.
-- LƯU Ý: lịch nằm trong BigQuery (Scheduled queries) — sửa lịch phải sửa trên
-- BigQuery (Scheduled queries → Refresh traffic_viz — dashboard → Edit), sửa
-- file trong repo không có tác dụng. ĐỪNG đặt lại 5 phút/lần: tốn ~355 GB/ngày.
-- Tổng quét khoảng 2,1 GB (trong hạn miễn phí 1 TiB/tháng của nhóm).
-- =====================================================================

-- 0. Tạo dataset traffic_viz nếu chưa có (nếu đã có thì bỏ qua, không sao)
CREATE SCHEMA IF NOT EXISTS traffic_viz OPTIONS (location = 'us-central1');

-- 1. Số liệu theo ngày (dashboard trang Tổng quan, Xu hướng)
CREATE OR REPLACE TABLE traffic_viz.daily AS
SELECT date, EXTRACT(DAYOFWEEK FROM date) IN (1, 7) AS cuoi_tuan,
       ROUND(AVG(congestion), 3) AS tac_tb,
       ROUND(AVG(IF(is_peak, congestion, NULL)), 3) AS tac_cao_diem,
       ROUND(COUNTIF(level = 'Tac') / COUNT(*), 3) AS ti_le_tac,
       COUNT(DISTINCT osm_way_id) AS so_tuyen,
       -- % ô 15 phút ở mức Tắc chỉ trong giờ cao điểm (cả ngày gồm ban đêm nên trông nhẹ)
       ROUND(COUNTIF(is_peak AND level = 'Tac') / NULLIF(COUNTIF(is_peak), 0), 3) AS ti_le_tac_cao_diem
FROM traffic_gold.way_fused_15min
WHERE date >= '2026-11-05' AND date NOT IN ('2026-11-07', '2026-11-09')
  AND date < CURRENT_DATE('Asia/Ho_Chi_Minh')  -- bỏ ngày hôm nay (chỉ có dữ liệu ban đêm → tụt biểu đồ)
GROUP BY 1, 2;

-- 2. Heatmap thứ × giờ (trang Theo giờ)
CREATE OR REPLACE TABLE traffic_viz.heatmap AS
SELECT EXTRACT(DAYOFWEEK FROM ts_15min AT TIME ZONE 'Asia/Ho_Chi_Minh') AS thu_so,
       ['CN','T2','T3','T4','T5','T6','T7'][OFFSET(EXTRACT(DAYOFWEEK FROM ts_15min AT TIME ZONE 'Asia/Ho_Chi_Minh') - 1)] AS thu,
       EXTRACT(HOUR FROM ts_15min AT TIME ZONE 'Asia/Ho_Chi_Minh') AS gio,
       ROUND(AVG(congestion), 3) AS tac_tb,
       -- % ô đang Ùn hoặc Tắc (chỉ số ≥ 0,4): cho biết bao nhiêu đường đang ùn tắc,
       -- trung bình tac_tb pha loãng giữa đường tắc và đường thoáng nên không cho thấy điều này
       ROUND(COUNTIF(level IN ('Un', 'Tac')) / COUNT(*), 3) AS ti_le_un_tac
FROM traffic_gold.way_fused_15min
WHERE date >= '2026-11-05' AND date NOT IN ('2026-11-07', '2026-11-09', '2026-12-10')  -- 10/12: sáng TomTom lỗi
  AND date < CURRENT_DATE('Asia/Ho_Chi_Minh')  -- cùng lý do với bảng daily
GROUP BY 1, 2, 3;

-- 3. Xếp hạng đường tắc giờ cao điểm, 14 ngày gần nhất, ngày thường (trang Top tuyến)
CREATE OR REPLACE TABLE traffic_viz.top_duong AS
SELECT d.name AS ten_duong, ANY_VALUE(d.highway) AS loai_duong,
       ROUND(AVG(f.congestion), 3) AS tac_cao_diem, COUNT(*) AS so_o,
       -- % thời gian cao điểm ở mức Tắc: xếp hạng theo cột này (trung bình cả tuyến pha loãng, không tuyến nào đạt 0,6)
       ROUND(COUNTIF(f.level = 'Tac') / COUNT(*), 3) AS ti_le_tac
FROM traffic_gold.way_fused_15min f
JOIN traffic_silver.dim_osm_way d USING (osm_way_id)
WHERE f.date >= DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 14 DAY)
  AND f.date < CURRENT_DATE('Asia/Ho_Chi_Minh')  -- 14 ngày trọn, không lấy hôm nay (mới có ban đêm)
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
  AND f.date < CURRENT_DATE('Asia/Ho_Chi_Minh')  -- cùng lý do với bảng top_duong
GROUP BY 1;

-- 5. TomTom vs HERE theo giờ, 7 ngày trọn gần nhất, ô có cả 2 nguồn (trang So sánh nguồn)
--    Tính sẵn ở đây để 05_so_sanh_nguon.sql đọc bảng nhỏ, không quét gold mỗi lần mở.
CREATE OR REPLACE TABLE traffic_viz.so_sanh_nguon AS
SELECT EXTRACT(HOUR FROM ts_5min AT TIME ZONE 'Asia/Ho_Chi_Minh') AS gio,
       ROUND(AVG(congestion_tomtom), 3) AS tomtom,
       ROUND(AVG(congestion_here_adj), 3) AS here_hieu_chinh,
       ROUND(AVG(congestion_fused), 3) AS hop_nhat
FROM traffic_gold.way_fused_5min
WHERE date BETWEEN DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 7 DAY)
               AND DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 1 DAY)
  AND n_sources = 2
GROUP BY 1;

-- 6. Mức khớp 2 nguồn tính trên TỪNG Ô 5 phút (cùng 7 ngày với bảng 5). Khung trống = cả ngày.
CREATE OR REPLACE TABLE traffic_viz.khop_2_nguon AS
SELECT IF(EXTRACT(HOUR FROM ts_5min AT TIME ZONE 'Asia/Ho_Chi_Minh') < 6,
          'Dem 0-5h', 'Ngay 6-23h') AS khung,
       ROUND(CORR(congestion_tomtom, congestion_here_adj), 3) AS tuong_quan,
       ROUND(AVG(ABS(congestion_tomtom - congestion_here_adj)), 3) AS lech_tb
FROM traffic_gold.way_fused_5min
WHERE date BETWEEN DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 7 DAY)
               AND DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 1 DAY)
  AND n_sources = 2
GROUP BY ROLLUP(1);

-- 7. Số ô 15 phút theo 4 mức mỗi ngày (biểu đồ cột chồng trang Tổng quan)
CREATE OR REPLACE TABLE traffic_viz.ti_le_4_muc AS
SELECT date, level, COUNT(*) AS n
FROM traffic_gold.way_fused_15min
WHERE date >= '2026-11-05' AND date NOT IN ('2026-11-07', '2026-11-09')
  AND date < CURRENT_DATE('Asia/Ho_Chi_Minh')
GROUP BY 1, 2;
