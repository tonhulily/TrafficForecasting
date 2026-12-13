-- =====================================================================
-- Trang 6 "HIỆN TẠI" — bản đồ giao thông theo mốc 5 phút MỚI NHẤT
-- Nguồn: traffic_live.way_live_5min (TV3), theo đúng mục 8 của HUONG_DAN_TV4:
--   1) đọc traffic_live.way_live_5min thay cho traffic_gold.way_fused_5min
--   2) thời gian = mốc mới nhất (SELECT MAX(ts_5min) …)
--   3) date >= hôm qua (bảng live chỉ giữ 7 ngày)
-- Live không có tên đường → JOIN dim_osm_way để lấy tên + toạ độ.
-- Hai chiều của cùng tuyến bị trùng chỗ trên bản đồ → gộp bằng MAX.
--
-- Save results → CSV → lưu thành dashboard/data/live.csv
-- (Dashboard HTML tự tải lại file này mỗi 5 phút; Looker Studio dùng
--  Custom query dưới đây với Data freshness = mức ngắn nhất.)
--
-- Kiểm tra traffic_live có dữ liệu chưa (chạy riêng nếu cần, gần như miễn phí):
--   SELECT COUNT(*) AS so_dong,
--          FORMAT_TIMESTAMP('%d/%m %H:%M', MAX(ts_5min), 'Asia/Ho_Chi_Minh') AS moi_nhat
--   FROM traffic_live.way_live_5min
--   WHERE date >= DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 1 DAY);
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
WHERE f.date >= DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 1 DAY)
  AND f.ts_5min = (SELECT MAX(ts_5min) FROM traffic_live.way_live_5min
                   WHERE date >= DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 1 DAY))
GROUP BY 1;
