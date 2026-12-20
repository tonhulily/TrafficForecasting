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

SELECT IF(EXTRACT(HOUR FROM ts_5min AT TIME ZONE 'Asia/Ho_Chi_Minh') < 6,
          'Dem 0-5h', 'Ngay 6-23h') AS khung,
       ROUND(CORR(congestion_tomtom, congestion_here_adj), 3) AS tuong_quan,
       ROUND(AVG(ABS(congestion_tomtom - congestion_here_adj)), 3) AS lech_tb
FROM traffic_gold.way_fused_5min
WHERE date BETWEEN DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 7 DAY)
               AND DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 1 DAY)
  AND n_sources = 2
GROUP BY ROLLUP(1);
