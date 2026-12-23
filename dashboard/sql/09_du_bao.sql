-- =====================================================================
-- Trang 7 "DỰ BÁO" — đọc bảng traffic_forecast.predictions của TV1
-- (theo forecasting/TV4_BAN_GIAO.md, mục 5)
--
-- Cột xuất ra: ten_duong, loai, so_doan, ngay, gio, horizon_min, thuc_te, du_bao
--   loai = loại đường OSM phổ biến nhất của tuyến, so_doan = số đoạn OSM được dự báo.
-- ngay, gio là MỐC ĐÍCH (giờ được dự báo, giờ Việt Nam), nên vài mốc có thể sang ngày kế tiếp.
--
-- Chọn dữ liệu:
--   - Chỉ lấy đợt dự báo TV1 nạp gần nhất (model_version có created_at mới nhất).
--     Trong bảng còn đợt cũ (lgbm_hist_v1) nên không lọc theo ngày hôm nay hay theo ngày.
--     Khi TV1 nạp đợt mới (16–22/12, 23–28/12...), trang tự chuyển sang đợt đó.
--   - Bỏ ngày 10/12 (sự cố API TomTom), cả khi là ngày gốc lẫn ngày đích.
--   - Thực tế chỉ lấy ô đo thật (imputed_share = 0), không lấy ô nội suy.
--   - Lấy TẤT CẢ tuyến có tên (~750 tuyến, ~33 MB). Không lưu thành một file:
--     export_bigquery.py --dubao tách ra data/du_bao_ds.csv (danh sách tuyến) và
--     data/du_bao/<id>.csv (mỗi tuyến một file ~40 KB); trang 7 chỉ tải tuyến đang xem.
--
-- Chạy: .venv/bin/python dashboard/export_bigquery.py --dubao
-- Không đưa CSV thật lên GitHub (TV1 dặn).
-- =====================================================================

WITH dot AS (                      -- đợt dự báo mới nhất
  SELECT model_version
  FROM traffic_forecast.predictions
  GROUP BY model_version
  ORDER BY MAX(created_at) DESC
  LIMIT 1
),
khoang AS (
  SELECT MIN(p.date) AS ngay_dau, MAX(p.date) AS ngay_cuoi
  FROM traffic_forecast.predictions p JOIN dot USING (model_version)
),
p AS (
  SELECT p.osm_way_id, p.direction, p.target_ts, p.horizon_min, p.congestion_pred
  FROM traffic_forecast.predictions p
  JOIN dot USING (model_version)
  WHERE p.date <> DATE '2026-12-10'
    AND DATE(p.target_ts, 'Asia/Ho_Chi_Minh') <> DATE '2026-12-10'
),
tuyen AS (                         -- mỗi tuyến: loại đường chính và số đoạn được dự báo
  SELECT TRIM(d.name) AS ten,
         APPROX_TOP_COUNT(d.highway, 1)[OFFSET(0)].value AS loai,
         COUNT(*) AS so_doan
  FROM (SELECT DISTINCT osm_way_id FROM p) x
  JOIN traffic_silver.dim_osm_way d USING (osm_way_id)
  WHERE NULLIF(TRIM(d.name), '') IS NOT NULL
  GROUP BY 1
),
t AS (
  SELECT osm_way_id, direction, ts_15min, congestion
  FROM traffic_gold.way_fused_15min, khoang
  WHERE date BETWEEN khoang.ngay_dau AND DATE_ADD(khoang.ngay_cuoi, INTERVAL 1 DAY)  -- +1 ngày cho mốc đích qua nửa đêm
    AND date <> DATE '2026-12-10'
    AND imputed_share = 0 AND congestion IS NOT NULL
)
SELECT c.ten AS ten_duong, c.loai, c.so_doan,
       DATE(p.target_ts, 'Asia/Ho_Chi_Minh') AS ngay,
       FORMAT_TIMESTAMP('%H:%M', p.target_ts, 'Asia/Ho_Chi_Minh') AS gio,
       p.horizon_min,
       ROUND(AVG(t.congestion), 3) AS thuc_te,
       ROUND(AVG(p.congestion_pred), 3) AS du_bao
FROM p
JOIN t ON t.osm_way_id = p.osm_way_id AND t.direction = p.direction AND t.ts_15min = p.target_ts
JOIN traffic_silver.dim_osm_way d ON d.osm_way_id = p.osm_way_id
JOIN tuyen c ON c.ten = TRIM(d.name)
GROUP BY 1, 2, 3, 4, 5, 6
ORDER BY 1, 4, 5, 6;
