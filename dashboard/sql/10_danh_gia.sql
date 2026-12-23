-- =====================================================================
-- Trang 7 "DỰ BÁO" — bảng sai số lấy thẳng từ kết quả chấm của TV1
-- (traffic_forecast.evaluation, theo forecasting/TV4_BAN_GIAO.md, mục 4).
--
-- Save results → CSV → lưu thành dashboard/data/danh_gia.csv
-- (hoặc chạy: .venv/bin/python dashboard/export_bigquery.py --dubao, xuất cùng du_bao.csv)
-- Có file này thì trang 7 dùng số của TV1 và tự ẩn nhãn "Dữ liệu mẫu".
--
-- Chọn dữ liệu:
--   - Kỳ chấm mới nhất (eval_end lớn nhất). Kỳ 09–15/12 chỉ có 6 ngày (bỏ 10/12).
--   - model: final_index = mô hình chính thức; giu_nguyen_hien_tai, trung_binh_lich_su
--     = 2 cách đoán đơn giản. Bỏ lightgbm_hist (bản cũ ngày 18/12).
--   - Mỗi tổ hợp lấy dòng created_at mới nhất nếu TV1 nạp lại.
-- granularity: doan = từng đoạn đường × chiều, duong = trung bình cả con đường.
-- Các tỷ lệ lưu từ 0 đến 1.
-- =====================================================================

SELECT granularity, model, horizon_min, scope, n,
       ROUND(mae, 4) AS mae, ROUND(rmse, 4) AS rmse,
       ROUND(trung_dung_muc, 3) AS trung_dung_muc,
       ROUND(bat_duoc_ca_tac, 3) AS bat_duoc_ca_tac,
       ROUND(bao_tac_la_dung, 3) AS bao_tac_la_dung,
       eval_start, eval_end
FROM traffic_forecast.evaluation
WHERE model IN ('final_index', 'giu_nguyen_hien_tai', 'trung_binh_lich_su')
  AND eval_end = (SELECT MAX(eval_end) FROM traffic_forecast.evaluation
                  WHERE model = 'final_index')
QUALIFY ROW_NUMBER() OVER (PARTITION BY eval_start, eval_end, granularity, model, horizon_min, scope
                           ORDER BY created_at DESC) = 1
ORDER BY granularity, scope, horizon_min, model;
