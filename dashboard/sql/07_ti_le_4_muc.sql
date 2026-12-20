-- Việc 3 (thống kê báo cáo): tỉ lệ 4 mức tắc theo ngày
-- Đầu ra → dashboard/data/ti_le_4_muc.csv (cột: date, level, n)
--
-- Đếm số ô 15 phút theo 4 mức của cột `level` (Thoang <0,2 · Dong 0,2–0,4 ·
-- Un 0,4–0,6 · Tac ≥0,6), đọc thẳng bảng gold (chỉ 4 dòng/ngày đầu ra).
-- Loại ngày lệch dữ liệu và ngày chưa trọn vẹn. Dùng cho biểu đồ phân bố
-- 4 mức + bảng tỉ lệ trong báo cáo.

SELECT date,
       level,
       COUNT(*) AS n
FROM traffic_gold.way_fused_15min
WHERE date BETWEEN '2026-11-05' AND DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 1 DAY)
  AND date NOT IN ('2026-11-07', '2026-11-09')
GROUP BY date, level
ORDER BY date, level;
