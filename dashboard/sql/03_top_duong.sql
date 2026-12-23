-- Xuất cho dashboard trang 3 (Top tuyến)
-- Save results → CSV → lưu thành dashboard/data/top_duong.csv

SELECT ten_duong, loai_duong, tac_cao_diem, so_o, ti_le_tac
FROM traffic_viz.top_duong
ORDER BY ti_le_tac DESC, tac_cao_diem DESC;
