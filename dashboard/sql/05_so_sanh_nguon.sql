-- Xuất cho dashboard trang 5 (So sánh nguồn TomTom vs HERE)
-- Save results → CSV → lưu thành dashboard/data/so_sanh_nguon.csv
--
-- Đọc thẳng bảng gold (bảng nhỏ: chỉ 24 dòng đầu ra), trung bình 7 ngày gần nhất,
-- chỉ tính các ô có cả 2 nguồn. HERE đã được TV2 hiệu chỉnh về thang TomTom.

SELECT EXTRACT(HOUR FROM ts_5min AT TIME ZONE 'Asia/Ho_Chi_Minh') AS gio,
       ROUND(AVG(congestion_tomtom), 3) AS tomtom,
       ROUND(AVG(congestion_here_adj), 3) AS here_hieu_chinh,
       ROUND(AVG(congestion_fused), 3) AS hop_nhat
FROM traffic_gold.way_fused_5min
WHERE date >= DATE_SUB(CURRENT_DATE('Asia/Ho_Chi_Minh'), INTERVAL 7 DAY)
  AND n_sources = 2
GROUP BY 1
ORDER BY 1;
