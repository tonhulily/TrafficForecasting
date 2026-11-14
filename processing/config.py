"""Cấu hình chung cho pipeline xử lý: đường dẫn lake và các quy tắc (ngưỡng) tiền xử lý, hợp nhất.

Mọi ngưỡng ở đây được mô tả trong DATA_CONTRACT.md (mục Tiền xử lý, Hợp nhất). Đổi ngưỡng thì cập nhật cả hai.
"""
import os
from pathlib import Path

# Thư mục gốc của lake. Trong Docker: /work/lake; chạy trực tiếp: ./lake
LAKE = Path(os.environ.get("LAKE_DIR", "lake"))
BRONZE_ROOTS = ["bronze/manual", "bronze/server"]

TIMEZONE = "Asia/Ho_Chi_Minh"
OSM_BBOX = (105.58, 20.79, 106.04, 21.21)

RULES = {
    "slot_minutes": 5,              # làm tròn ts_slot xuống mốc 5 phút -> ts_5min
    "max_speed_kmh": 150.0,         # tốc độ ngoài [0, 150] -> is_valid = false
    "max_rel_speed": 1.5,           # tỉ lệ tốc độ ngoài [0, 1.5] -> is_valid = false
    "min_rel_for_free_flow": 0.05,  # TomTom: chỉ suy ra free-flow = speed / rel khi rel >= ngưỡng này
    "here_realtime_min_conf": 0.7,  # HERE: confidence > 0.7 là real-time; = 0.7 là dữ liệu lịch sử
    "level_thresholds": (0.2, 0.4, 0.6),   # congestion < 0.2 Thoáng | < 0.4 Đông | < 0.6 Ùn | còn lại Tắc
    "level_names": ("Thoang", "Dong", "Un", "Tac"),

    "osm_sample_step_m": 15.0,      # lấy mẫu dọc đoạn đường mỗi 15 m
    "osm_max_dist_m": 25.0,         # điểm mẫu cách đường OSM tối đa 25 m
    "osm_max_angle_deg": 45.0,      # lệch hướng tối đa 45 độ (cùng chiều) hoặc >= 135 độ (ngược chiều)
    # OSM chia 1 con đường dài thành nhiều tuyến ngắn -> đoạn dài thường nằm trọn trên ~10 tuyến, mỗi tuyến < 20%.
    # Kiểm chứng trên toàn bộ dữ liệu 04–11/11 (DATA_CONTRACT.md mục 3): gán theo ">= 20% hoặc >= 100 m" cho
    # độ nhất quán với nguồn còn lại ngang các đoạn ghép chắc chắn; tuyến khớp 45–100 m yếu hơn nên không gán.
    "osm_min_share": 0.2,           # gán số liệu cho tuyến chiếm >= 20% chiều dài đoạn ...
    "osm_min_len_m": 100.0,         # ... hoặc khớp >= 100 m
    "osm_noise_len_m": 45.0,        # tuyến khớp < 45 m (và < 20%) coi là nhiễu ở nút giao, không tính vào độ phủ
    "osm_min_matched": 0.5,         # đoạn dùng được khi độ phủ (tổng chiều dài khớp OSM) >= 50%
    # Đổi các khoá osm_* thì osm_match tự ghép lại toàn bộ đoạn và run_daily xử lý lại mọi ngày.

    "tomtom_weight": 1.0,           # trọng số chất lượng TomTom
    "here_hist_weight": 0.0,        # HERE dữ liệu lịch sử (confidence = 0.7) không mang thông tin thời gian thực:
                                    # trọng số 0 khi có TomTom; chỉ dùng khi tuyến không có nguồn nào khác
    # TomTom chỉ có tốc độ (layer absolute không khớp layer relative): suy congestion = 1 - speed / free-flow
    # tham chiếu của tuyến (trung vị speed / rel ở các mốc có cả 2 layer). Kiểm chứng 09/11: MAE 0.020.
    "ff_ref_min_obs": 10,           # cần >= 10 mốc có cả 2 layer mới có free-flow tham chiếu
    "min_rel_for_ff_ref": 0.05,
    # Hiệu chỉnh HERE về thang TomTom: c_T ≈ a + b * c_HERE theo loại đường OSM, cộng phần dư từng tuyến (đã co)
    "calib_min_quality": 0.7,       # chỉ dùng mốc HERE real-time để học hiệu chỉnh
    "calib_min_n": 2000,            # loại đường có < 2000 mốc chung dùng hệ số chung
    "calib_slope_range": (0.3, 1.5),
    "resid_shrink_k": 24,           # phần dư tuyến: n*mean / (n + k)
    # Cách gộp: "weighted" = trung bình theo trọng số chất lượng; "priority" = TomTom trước, HERE khi thiếu TomTom.
    # Chọn theo processing/analysis/evaluate_fusion.py (reports/fusion_eval.md, kiểm tra 09/11, 10/11, 11/11):
    # "weighted" độ phủ cao nhất, MAE bằng/tốt hơn TomTom đơn lẻ, RMSE thấp hơn ~8% ở cả 15/30/60 phút.
    "fusion_mode": "weighted",
    "impute_max_gap_min": 15,       # nội suy khi 2 điểm có dữ liệu kề trước/sau cách mốc thiếu <= 15 phút
    "feature_lookback_days": 7,     # features cần dữ liệu 7 ngày trước (cùng giờ tuần trước)
    "target_horizons_min": (15, 30, 60),   # cột mục tiêu dự báo trong features_15min
}

PEAK_WINDOWS_MIN = [(390, 570), (990, 1170)]   # 06:30–09:30, 16:30–19:30 -> 5 phút
DAY_WINDOW_MIN = (360, 1260)                    # 06:00–21:00 -> 15 phút; còn lại 30 phút