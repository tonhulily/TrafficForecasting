# DATA_CONTRACT – Quy ước dữ liệu

Phần **thu thập** (Bronze) do TV1 quản lý: xem docstring đầu file crawler `crawler_here_tomtom.py`.
Tài liệu này ghi **quy tắc tiền xử lý và hợp nhất** (TV2) mà code trong `processing/` thực hiện.
Mọi ngưỡng nằm trong `processing/config.py` (`RULES`). Đổi ngưỡng thì cập nhật cả hai nơi.

## 1. Tổ chức lake

```
lake/
├── bronze/
│   ├── manual/   dữ liệu crawl thủ công 04/11 – 20:00 09/11 (giải nén từ zip)
│   └── server/   đồng bộ từ gs://hanoi-traffic-data-project-1e7fe284-72ce-467c-baf/landing (từ 21:49 09/11)
│       cả hai cùng cấu trúc: raw/ parsed/ manifest/ theo source=<tomtom|here>/date=YYYY-MM-DD/hour=HH
├── reference/osm/overpass_ways.json.gz        mạng đường OSM (tải 1 lần)
├── silver/
│   ├── segment_obs/source=/date=/              mỗi đoạn × mốc 5 phút (đã làm sạch)       [Parquet]
│   ├── dim_segment/                            hình học mỗi (source, seg_key)            [Parquet]
│   ├── dim_osm_way/data.parquet                tuyến OSM: tên có dấu, loại đường, một chiều
│   └── segment_osm_match/data.parquet          đoạn -> tuyến OSM × chiều, share
├── gold/
│   ├── way_5min_by_source/date=/               tuyến × chiều × nguồn × 5 phút
│   ├── dim_way_free_flow/                      free-flow tham chiếu TomTom mỗi tuyến × chiều
│   ├── dim_source_calibration/                 hệ số hiệu chỉnh HERE -> TomTom theo loại đường
│   ├── dim_source_bias/                        phần dư hiệu chỉnh HERE mỗi tuyến × chiều
│   ├── way_fused_5min/date=/                   BẢNG CHÍNH sau hợp nhất
│   ├── way_fused_15min/date=/                  chuỗi đều 15 phút
│   ├── features_15min/date=/                   feature cho dự báo
│   └── quality_daily/date=*.json               báo cáo chất lượng
├── _stats/silver/date=*.json                   số dòng đọc / sau loại trùng
└── _state/bronze_fingerprints.json             ngày nào đã xử lý (để chạy tăng dần)
```

## 2. Tiền xử lý Bronze → Silver (`processing/common/clean.py`)

| # | Bước | Quy tắc |
|---|---|---|
| 1 | Ép kiểu | Bỏ dòng JSON hỏng và dòng không có `seg_key`. `ts_slot`, `fetch_ts_utc`, `source_updated` → timestamp |
| 2 | Đơn vị, ghép layer | HERE: crawler đã đổi m/s → km/h. TomTom: ghép layer `relative` và `absolute` theo `seg_key` + `ts_5min` (full outer join); `free_flow_kmh = speed_kmh / rel_speed` khi `rel_speed ≥ 0.05` |
| 3 | Thời gian | Múi giờ Asia/Ho_Chi_Minh. `ts_5min` = `ts_slot` làm tròn xuống mốc 5 phút; `date`, `hour` lấy từ `ts_5min` |
| 4 | Loại trùng | Khoá `source + tile_type + seg_key + ts_5min`; giữ bản có `fetch_ts_utc` muộn nhất (trùng do 2 đợt crawl chồng nhau, chạy lại, vùng đệm tile) |
| 5 | Giá trị thiếu | Giữ `null`, không điền 0. `is_closed = road_closure OR traversability = 'closed'` |
| 6 | Độ tin cậy | HERE: `is_realtime = confidence > 0.7` (0.7 = dữ liệu lịch sử). TomTom: `true` |
| 7 | Bất thường | `invalid_reason` (nhiều lý do cách nhau dấu phẩy): `speed_out_of_range` (ngoài 0–150 km/h), `free_flow_nonpositive`, `rel_out_of_range` (ngoài 0–1.5), `no_measure` (không có cả rel_speed lẫn tốc độ, và không đóng đường), `bad_length`. `is_valid = invalid_reason IS NULL`. Đoạn TomTom chỉ có tốc độ (`has_rel = false`, 12–16% dòng) **vẫn hợp lệ**: congestion để trống ở silver, tính ở gold theo tuyến OSM |
| 8 | Tách hình học | `coords` chỉ lưu 1 lần trong `silver/dim_segment` (`coords_json`); bảng sự kiện bỏ toạ độ |
| 9 | Gắn OSM | Gắn tuyến OSM chính (share lớn nhất): `osm_way_id`, `direction`, `osm_name` (tiếng Việt có dấu), `highway` |
| 10 | Biến dẫn xuất | `congestion_index = 1 − min(rel_speed, 1)`; đường đóng = 1; dòng không hợp lệ = null. `level`: < 0.2 Thoang, < 0.4 Dong, < 0.6 Un, còn lại Tac |

**Cột của `silver/segment_obs`:** source, seg_key, ts_5min, date, hour, run_id, fetch_ts_utc, speed_kmh, free_flow_kmh, rel_speed, congestion_index, level, is_valid, invalid_reason, is_closed, is_realtime, confidence, jam_factor, length_m, road_class, region_id, coverage, has_rel, has_abs, source_updated, osm_way_id, direction, osm_name, highway.

## 3. Ghép tuyến OSM (`processing/batch/osm_match.py`)

- Mạng đường: Overpass, `highway` ∈ motorway … tertiary, unclassified, residential, living_street, road và các `*_link`, trong `OSM_BBOX` = 105.58–106.04, 20.79–21.21 (**rộng hơn vùng crawl** 105.65–105.95, 20.90–21.12, vì tile TomTom và đoạn HERE kéo ra ngoài vùng crawl; tải đúng vùng crawl thì thiếu các đường ở rìa). Giữ nguyên mọi tag (cần `junction=roundabout` để biết vòng xuyến là đường một chiều, `name:vi`). Đổi `OSM_BBOX` thì pipeline tự tải lại OSM, ghép lại toàn bộ đoạn và xử lý lại silver/gold mọi ngày.
- Lấy mẫu mỗi 15 m dọc đoạn; mỗi điểm chọn cạnh OSM gần nhất ≤ 25 m, lệch hướng ≤ 45° (`direction = +1`, cùng thứ tự node OSM) hoặc ≥ 135° (`−1`). Đường một chiều (`oneway`, vòng xuyến, motorway) chỉ nhận chiều cho phép.
- `share` = tỉ lệ điểm mẫu rơi vào (tuyến, chiều); chiều dài khớp = `share × chiều dài đoạn`.
- `matched_share` (độ phủ) = tổng `share` của các tuyến có share ≥ 0.2 **hoặc** khớp ≥ 45 m (tuyến khớp ngắn hơn coi là nhiễu ở nút giao).
- Gán số liệu (dòng trong `segment_osm_match`) cho tuyến có share ≥ 0.2 **hoặc** khớp ≥ 100 m.
- `seg_matched` khi độ phủ ≥ 0.5 và có ≥ 1 tuyến được gán. Chỉ đoạn `seg_matched` vào gold, trọng số `length_m × share`.
- Đổi các khoá `osm_*` trong `RULES` thì pipeline tự ghép lại toàn bộ đoạn (so với `segment_osm_match/rules.json`) và xử lý lại silver/gold mọi ngày.

**Vì sao không chỉ dùng "tuyến ≥ 20%"** (quy tắc trước 12/11): OSM chia một con đường dài thành nhiều tuyến ngắn.
Trên dữ liệu 04–11/11, các đoạn bị quy tắc cũ loại (TomTom 12%, HERE 9% số đoạn; 21–23% chiều dài) có trung vị
độ phủ OSM **100%**, đi qua trung vị 10–11 tuyến OSM, nhưng không tuyến nào ≥ 20% đoạn. Tức là đoạn nằm trọn
trên đường OSM nhưng bị loại nhầm, thiệt nhiều nhất cho các đoạn dài (trục chính, cao tốc, quốc lộ).

Kiểm chứng (toàn bộ đoạn): so diễn biến congestion của đoạn nguồn X với tuyến OSM đó ở nguồn còn lại
(đo độc lập), sau khi trừ nhịp chung toàn thành phố. Trung vị tương quan:

| Cặp đoạn – tuyến | TomTom | HERE |
|---|---|---|
| Đang ghép theo quy tắc cũ | 0,124 | 0,143 |
| Tuyến mới gán thêm vào đoạn đã ghép | 0,151 | 0,157 |
| Đoạn trước bị loại, nay dùng được | 0,123 | 0,165 |
| Gán vào tuyến ngẫu nhiên (mức ghép sai) | 0,004 | 0,007 |
| (thử) Tuyến khớp 45–100 m – không gán | 0,115 | 0,102 |

Cặp mới nhất quán ngang cặp cũ, ổn định ở cả dữ liệu thủ công (04–09/11) và server (10/11+). Không đoạn nào
được quy tắc cũ dùng mà quy tắc mới bỏ. Bỏ hẳn điều kiện độ phủ ≥ 50% được thêm ít (~2% đoạn) nên giữ lại làm
điều kiện an toàn. Độ phủ ghép theo chiều dài: TomTom 78,9% → 99,0%, HERE 77,5% → 98,2%.

Kết quả sau khi áp dụng (xử lý lại 04–12/11, cùng dữ liệu, ngày kiểm tra 11/11):

| | Quy tắc cũ | Quy tắc mới |
|---|---|---|
| Tuyến × chiều có dữ liệu (11/11) | 6.745 (2.200 km) | 7.059 (2.336 km) |
| Tuyến × chiều có HERE (cả kỳ) | 2.490 | 3.540 |
| Ô 5 phút có cả 2 nguồn | 24,6% | 40,9% |
| Hiệu chỉnh HERE → TomTom (MAE) | 0,121 | 0,116 |
| Dự báo giữ nguyên 15 phút, **trên đúng các ô cũ** (MAE / RMSE) | 0,0707 / 0,1186 | 0,0694 / 0,1160 |
| Ô 15 phút mới có thêm (11/11) | – | +69.530 (+17%) |

Trên các ô cũ, giá trị hợp nhất gần như không đổi (trung vị chênh 0,0004) và sai số dự báo giảm nhẹ ở cả 15/30/60 phút.

## 4. Hợp nhất 2 nguồn Silver → Gold (`processing/common/fusion.py`)

### 4.1. Đặc điểm dữ liệu quyết định cách xử lý (đo trên dữ liệu 04–10/11)

| Đặc điểm | Hệ quả | Cách xử lý |
|---|---|---|
| TomTom cắt đường thành đoạn **theo mức giao thông**; `seg_key` = mã băm toạ độ đoạn | `seg_key` TomTom **không ổn định** (2 lượt cách 5 phút chỉ giữ 80%; 7 ngày có 66.457 mã) | Mã ổn định của TomTom là **tuyến OSM × chiều**, không phân tích theo `seg_key` |
| Layer relative (bước 0,01) và absolute (bước 1 km/h) **cắt khác chỗ** | 18% (cao điểm) – 45% (đêm) đoạn absolute không có đoạn relative trùng | Ghép 2 layer **ở mức tuyến OSM**: congestion từ relative, tốc độ từ absolute |
| HERE ~25–50% dòng là dữ liệu lịch sử (confidence 0,7) | Không phản ánh giao thông thật lúc đó | Trọng số 0 khi có TomTom |
| HERE lệch TomTom khác nhau theo tuyến và theo mức tắc (đêm +0,08, cao điểm −0,09) | Trừ 1 hằng số không đủ | Hiệu chỉnh tuyến tính theo loại đường + phần dư từng tuyến |
| HERE trễ ~92 s so với lúc crawl; 3 tiến trình chạy cùng mốc | Đồng bộ thời gian tốt | Gộp theo mốc 5 phút |

### 4.2. Quy tắc

| Bước | Quy tắc |
|---|---|
| Theo từng nguồn (`way_5min_by_source`) | Mỗi tuyến × chiều × 5 phút × nguồn. Trọng số chiều dài `w = length_m × share`; chất lượng `q`: TomTom 1.0, HERE real-time = `confidence`, HERE lịch sử = **0**. `congestion` = trung bình theo `w·q` (ô chỉ có HERE lịch sử: theo `w`, `quality = 0`); `speed` theo `w`. TomTom: `free_flow = speed / (1 − congestion)` của tuyến |
| Free-flow tham chiếu (`dim_way_free_flow`) | Trung vị free-flow TomTom mỗi tuyến × chiều (≥ 10 mốc). Ô TomTom chỉ có tốc độ: `congestion = 1 − speed / ff_ref`, `tomtom_derived = true`. Kiểm chứng: MAE 0,021, tương quan 0,977. Thực tế gần như không cần (ghép theo tuyến đã đủ) |
| Hiệu chỉnh HERE (`dim_source_calibration`, `dim_source_bias`) | Trên ô có cả 2 nguồn, TomTom đo trực tiếp, HERE real-time: học `c_T = a + b·c_HERE` theo loại đường OSM (≥ 2000 mốc, `b` kẹp trong [0,3; 1,5]; còn lại dùng hệ số chung `*`). Phần dư mỗi tuyến `r = n·mean / (n + 24)`. `c_HERE_adj = clip(a + b·c_HERE + r, 0, 1)`. Học lại trên toàn bộ lịch sử mỗi lần chạy |
| Gộp (`fusion_mode = weighted`) | Có cả 2: `(q_T·c_T + q_H·c_HERE_adj) / (q_T + q_H)`; thiếu 1 nguồn dùng nguồn còn lại (kể cả HERE lịch sử, khi đó `confidence_fused` thấp). Tốc độ, free-flow gộp tương tự. Cột kèm: `n_sources`, `sources` (T/H/TH), `confidence_fused`, `congestion_tomtom`, `tomtom_derived`, `congestion_here`, `congestion_here_adj`, `here_quality` |
| Nội suy | Lưới = tuyến × chiều có dữ liệu trong ngày × các mốc crawl của ngày. Ô thiếu được nội suy tuyến tính khi điểm có dữ liệu liền trước và liền sau đều cách ô đó ≤ 15 phút; `is_imputed = true`, `n_sources = 0` |
| 15 phút | `ts_15min` = làm tròn xuống 15 phút; trung bình các mốc 5 phút; giữ thêm `congestion_tomtom`, `congestion_here_adj`, `share_both_sources`. Ngoài giờ cao điểm lịch crawl 30 phút nên có ô 15 phút để trống. `is_peak`: 06:30–09:30, 16:30–19:30 |
| Feature + mục tiêu (`features_15min`) | Mỗi dòng = trạng thái tuyến tại `ts_15min` (chỉ dùng thông tin có tại thời điểm đó): `congestion`, `congestion_tomtom`, `congestion_here_adj`, `here_quality`, `n_sources`, `lag_1..4`, `rolling_mean_1h`, `same_time_yesterday`, `same_time_last_week`, `hour`, `minute_of_day`, `dow` (1 = Chủ nhật), `is_weekend`, `is_peak`, `road_name`, `highway`. **Mục tiêu**: `target_15min`, `target_30min`, `target_60min` = congestion hợp nhất sau 15/30/60 phút. Join theo thời gian chính xác nên đúng cả khi chuỗi có chỗ trống |

### 4.3. Vì sao chọn `weighted` (reports/fusion_eval.md)

Học trên 04–08/11, kiểm tra trên 09/11; dự báo baseline "giữ nguyên" so với congestion TomTom đo trực tiếp:
cách `weighted` có độ phủ cao nhất (74,5% / 87,0% / 79,5% ở 15/30/60 phút), MAE bằng hoặc tốt hơn TomTom đơn lẻ
và RMSE thấp hơn ~8%; tốt hơn cách cũ (trừ độ lệch, HERE lịch sử 0,3) và cách ưu tiên TomTom.
Kiểm tra lại trên ngày độc lập 10/11 (học trên 04–09/11) cho cùng kết luận (xem `reports/code_review.md`).
Sau khi đổi quy tắc ghép OSM (12/11), kiểm tra trên 11/11 (học trên 04–10/11): `weighted` vẫn có MAE thấp nhất ở 15 và
60 phút và RMSE thấp hơn TomTom đơn lẻ 10–12% ở mọi tầm; ở 30 phút cách ưu tiên TomTom có MAE thấp hơn (0,0854 so với
0,0896) nhưng RMSE cao hơn nhiều (0,1419 so với 0,1287), nên giữ `weighted`.

## 6. Nơi lưu trữ

| Nơi | Nội dung |
|---|---|
| `gs://hanoi-traffic-data-project-1e7fe284-72ce-467c-baf/landing/` | Raw + parsed + manifest từ server (crawler đẩy mỗi giờ) |
| `gs://…/manual/` | Dữ liệu crawl thủ công 04/11 – 20:00 09/11 (cùng cấu trúc) |
| `gs://…/silver/`, `gs://…/gold/` | Kết quả xử lý, `run_daily` đẩy lên sau mỗi lần chạy |
| Laptop `lake/` | Bản làm việc: bronze (laptop chỉ đồng bộ `parsed/` + `manifest/`), silver, gold |

## 5. Xử lý tăng dần

`processing/run_daily.py` tính dấu vân tay (đường dẫn, kích thước, thời gian sửa) các file parsed của từng ngày.
Ngày mới hoặc có file thay đổi mới được xử lý lại; gold ghi đè đúng partition `date` đó.
Feature được tính lại cho ngày đó và 7 ngày sau (vì chúng dùng lag "cùng giờ tuần trước").
