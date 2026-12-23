-- Xuất cho dashboard trang 1 (Tổng quan)
-- BigQuery → chạy query → Save results → CSV (local file)
-- → lưu thành dashboard/data/daily.csv
--
-- Nếu dataset traffic_viz chưa tồn tại: chạy sql/00_tao_bang_traffic_viz.sql trước.

SELECT date, cuoi_tuan, tac_tb, tac_cao_diem, ti_le_tac, so_tuyen, ti_le_tac_cao_diem
FROM traffic_viz.daily
WHERE date >= '2026-11-05'
ORDER BY date;
