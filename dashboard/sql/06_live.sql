-- =====================================================================
-- Trang 6 "HIỆN TẠI" — bản đồ giao thông theo mốc 5 phút MỚI NHẤT
-- Nguồn: traffic_live.way_live_5min (TV3).
--
-- Bản 20/12: quét ít hơn bản cũ — mốc mới nhất chỉ tìm trong cửa sổ 2 giờ
-- gần nhất (quét cột ts_5min) thay vì quét nguyên ngày hôm qua.
-- Mỗi lần chạy quét khoảng 19 MB: điều kiện ts_5min >= 2 giờ trước ở ngoài giúp BigQuery chỉ đọc
-- các phân vùng giờ gần nhất (thiếu điều kiện này quét cả 7 ngày, ~123 MB).
--
-- Live không có tên đường (theo HUONG_DAN_TV4 mục 8) → JOIN dim_osm_way
-- để lấy tên + toạ độ. (Nếu TV3 đã thêm cột road_name vào bảng live thì
-- đổi ANY_VALUE(d.name) thành ANY_VALUE(f.road_name).)
-- Hai chiều của cùng tuyến bị trùng chỗ trên bản đồ → gộp bằng MAX.
--
-- Dashboard HTML: Save results → CSV → lưu thành dashboard/data/live.csv
--   (cron export_bigquery.py --live mỗi 15 phút)
--
-- Kiểm tra traffic_live có dữ liệu chưa + xem kiểu cột (gần như miễn phí):
--   SELECT COUNT(*) AS so_dong,
--          MAX(ts_5min) AS moi_nhat
--   FROM traffic_live.way_live_5min
--   WHERE ts_5min >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 2 HOUR);
--   SELECT column_name, data_type FROM traffic_live.INFORMATION_SCHEMA.COLUMNS
--   WHERE table_name = 'way_live_5min' ORDER BY ordinal_position;
-- Nếu trả 0 dòng → traffic_live chưa có dữ liệu, báo TV3.
-- =====================================================================

SELECT f.osm_way_id,
       ANY_VALUE(d.name) AS ten_duong,
       ROUND(MAX(f.congestion_fused), 3) AS congestion,
       FORMAT_TIMESTAMP('%d/%m %H:%M', MAX(f.ts_5min), 'Asia/Ho_Chi_Minh') AS luc,
       ANY_VALUE(ST_ASTEXT(ST_GEOGFROMGEOJSON(
         CONCAT('{"type":"LineString","coordinates":', d.coords_json, '}'),
         make_valid => TRUE))) AS wkt
FROM traffic_live.way_live_5min f
JOIN traffic_silver.dim_osm_way d USING (osm_way_id)
WHERE f.ts_5min >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 2 HOUR)  -- để BigQuery chỉ đọc 2 giờ gần nhất
  AND f.ts_5min = (SELECT MAX(ts_5min) FROM traffic_live.way_live_5min
                   WHERE ts_5min >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 2 HOUR))
GROUP BY 1;
