-- Xuất cho dashboard trang 4 (Bản đồ)
-- Save results → CSV → lưu thành dashboard/data/ban_do_cao_diem.csv
-- Khoảng 6.300 dòng (mỗi dòng 1 tuyến OSM, có hình đường dạng WKT).

SELECT osm_way_id, ten_duong, tac_sang, tac_chieu, ST_ASTEXT(geom) AS wkt
FROM traffic_viz.ban_do_cao_diem;
