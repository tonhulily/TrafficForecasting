-- =====================================================================
-- Trang 7 "DỰ BÁO" — chạy khi TV1 đã có bảng traffic_forecast.predictions
-- (trước đó trang 7 dùng dữ liệu mẫu data/du_bao.csv do gen_du_bao_mau.py sinh)
--
-- Cột xuất ra (đúng định dạng file mẫu): ten_duong, ngay, gio, horizon_min,
-- thuc_te, du_bao. Khoảng ngày tự trôi: 7 ngày trọn gần nhất + 1 ngày dự phòng
-- cho dự báo qua nửa đêm.
--
-- Save results → CSV → lưu thành dashboard/data/du_bao.csv
-- (hoặc chạy: .venv/bin/python dashboard/export_bigquery.py --dubao)
-- Xong nhớ xoá nhãn "Dữ liệu mẫu" ở dashboard/index.html (id="dubao-badge").
-- =====================================================================

WITH thuc_te AS (
  SELECT osm_way_id, direction, ts_15min, congestion
  FROM traffic_gold.way_fused_15min
  WHERE date BETWEEN DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 8 DAY)
                 AND CURRENT_DATE('Asia/Ho_Chi_Minh')   -- thêm 1 ngày cho dự báo qua nửa đêm
)
SELECT d.name AS ten_duong,
       DATE(p.target_ts, 'Asia/Ho_Chi_Minh') AS ngay,
       FORMAT_TIMESTAMP('%H:%M', p.target_ts, 'Asia/Ho_Chi_Minh') AS gio,
       p.horizon_min,
       ROUND(AVG(t.congestion), 3) AS thuc_te,
       ROUND(AVG(p.congestion_pred), 3) AS du_bao
FROM traffic_forecast.predictions p
JOIN thuc_te t
  ON t.osm_way_id = p.osm_way_id AND t.direction = p.direction AND t.ts_15min = p.target_ts
JOIN traffic_silver.dim_osm_way d ON d.osm_way_id = p.osm_way_id
WHERE p.date BETWEEN DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 8 DAY)
                 AND DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 1 DAY)
  AND d.name IS NOT NULL
GROUP BY 1, 2, 3, 4;
