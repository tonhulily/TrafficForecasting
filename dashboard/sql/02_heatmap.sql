-- Xuất cho dashboard trang 2 (Theo giờ — heatmap)
-- Save results → CSV → lưu thành dashboard/data/heatmap.csv

SELECT thu_so, thu, gio, tac_tb
FROM traffic_viz.heatmap
ORDER BY thu_so, gio;
