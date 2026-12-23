-- Xuất cho dashboard trang 5 (So sánh nguồn TomTom vs HERE)
-- Save results → CSV → lưu thành dashboard/data/so_sanh_nguon.csv
--
-- Đọc bảng traffic_viz.so_sanh_nguon (tính sẵn mỗi sáng 08:00 trong 00_tao_bang_traffic_viz.sql):
-- 7 ngày trọn gần nhất, chỉ ô có cả 2 nguồn. HERE đã được TV2 hiệu chỉnh về thang TomTom.

SELECT gio, tomtom, here_hieu_chinh, hop_nhat
FROM traffic_viz.so_sanh_nguon
ORDER BY gio;
