-- Việc 3 (thống kê báo cáo): tỉ lệ 4 mức tắc theo ngày
-- Đầu ra → dashboard/data/ti_le_4_muc.csv (cột: date, level, n)
--
-- Đếm số ô 15 phút theo 4 mức của cột `level` (Thoang <0,2 · Dong 0,2–0,4 ·
-- Un 0,4–0,6 · Tac ≥0,6), đọc bảng traffic_viz.ti_le_4_muc (4 dòng/ngày).
-- Loại ngày lệch dữ liệu và ngày chưa trọn vẹn. Dùng cho biểu đồ phân bố
-- 4 mức + bảng tỉ lệ trong báo cáo.

SELECT date, level, n
FROM traffic_viz.ti_le_4_muc   -- tính sẵn mỗi sáng trong 00_tao_bang_traffic_viz.sql
ORDER BY date, level;
