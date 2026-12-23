-- =====================================================================
-- Mục 6 báo cáo THONG_KE_BAO_CAO: mức khớp TomTom vs HERE tính trên
-- TỪNG Ô 5 phút (không phải trên 24 số trung bình theo giờ — trung bình
-- làm mượt nên tương quan cao giả 0,992).
-- 7 ngày trọn vẹn gần nhất, chỉ ô có cả 2 nguồn (n_sources = 2).
-- ROLLUP trả 3 dòng: "Ngay 6-23h", "Dem 0-5h", và dòng khung trống = cả ngày.
--
-- Save results → CSV → lưu thành dashboard/data/khop_2_nguon.csv
-- (thong_ke_bao_cao.py sẽ tự dùng file này nếu có)
-- =====================================================================

SELECT khung, tuong_quan, lech_tb
FROM traffic_viz.khop_2_nguon   -- tính sẵn mỗi sáng trong 00_tao_bang_traffic_viz.sql
ORDER BY khung;
