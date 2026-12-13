-- Xuất cho dashboard trang 3 (Top tuyến)
-- Save results → CSV → lưu thành dashboard/data/top_duong.csv

SELECT ten_duong, loai_duong, tac_cao_diem, so_o
FROM traffic_viz.top_duong
ORDER BY tac_cao_diem DESC;
