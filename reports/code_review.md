# Báo cáo rà soát code xử lý dữ liệu và dữ liệu trong Docker

Ngày rà soát: 10/11/2026 · Phạm vi: `processing/` (tiền xử lý, hợp nhất, chạy hằng ngày) và dữ liệu lake (04/11 → 10/11)

## 1. Kết luận

- **Logic xử lý đúng.** 25/25 kiểm tra tính đúng trên toàn bộ Silver/Gold đều PASS (mục 3); 2 ngày kiểm tra độc lập
  (09/11 và 10/11) cùng xác nhận cách hợp nhất đang dùng là tốt nhất (mục 5).
- **Phần vận hành có 6 điểm chưa hợp lý, đã sửa** (mục 4). Quan trọng nhất: dữ liệu bị nhân đôi trên laptop và
  silver/gold, dữ liệu crawl thủ công chỉ có trên laptop. Sau khi sửa: không còn nhân đôi, mọi dữ liệu đã có trên bucket.

## 2. Dữ liệu trong Docker (trước khi sửa)

| Kiểm tra | Kết quả |
|---|---|
| Volume `traffic-lake` so với `D:\TrafficForecasting\lake` | Khớp hoàn toàn: cùng 4.014 file bronze; cùng số dòng silver và 3 bảng gold ở cả 7 ngày |
| File tạm sót lại (`_tmp_*`, `*.tmp`) | Không có |
| Trạng thái đã xử lý | Đủ 7 ngày |
| Vấn đề | **Dữ liệu tồn tại 2 bản** (volume + ổ D:, mỗi bản ~1,1 GB, tăng ~0,4 GB/ngày tổng cộng) |

Volume được dùng vì lần chạy đầu Spark báo `Input/output error`. Đã xác định nguyên nhân thật là **ổ C: đầy 100%**
(ổ ảo Docker khi đó nằm trên C:), không phải thư mục chia sẻ. Chạy lại toàn bộ đọc/ghi thẳng ổ D: (2.000 file gz đọc
song song): **172 giây, không lỗi, số dòng giống hệt** → đã xoá volume.

## 3. Kiểm tra tính đúng của dữ liệu đầu ra (`processing/analysis/validate_outputs.py`)

| Nhóm | Kiểm tra | Kết quả |
|---|---|---|
| Silver (4.060.985 dòng) | Không trùng khoá; partition date khớp ngày VN; `ts_5min` đúng mốc 5 phút; congestion ∈ [0,1]; dòng hợp lệ luôn có rel hoặc tốc độ; dòng không hợp lệ không có congestion; HERE real-time ⇔ confidence > 0.7 | 7/7 PASS |
| Gold theo nguồn (4.085.969 dòng) | Không trùng khoá; congestion, quality ∈ [0,1] | 2/2 PASS |
| Gold hợp nhất 5 phút (3.326.419 dòng) | Không trùng khoá; congestion_fused không null, ∈ [0,1]; ô nội suy ⇔ `n_sources = 0`; `sources` khớp `n_sources`; `congestion_here_adj` trống khi không có HERE; ô chỉ TomTom = giá trị TomTom; partition date đúng | 7/7 PASS |
| 15 phút + feature (2.061.775 dòng) | Không trùng khoá; 1–3 mốc 5 phút mỗi ô; `target_15/30/60` đúng là giá trị +15/+30/+60 phút; `lag_1` = −15 phút; `same_time_yesterday` = −1 ngày; **không có mục tiêu ở nơi không có dữ liệu tương lai** | 9/9 PASS |

Bộ kiểm tra này giờ **tự chạy cuối mỗi lần `run_daily`**; nếu có FAIL thì dừng và **không lưu trạng thái** (lần sau sẽ xử lý lại).

## 4. Điểm chưa hợp lý đã sửa

| # | Vấn đề | Hậu quả | Đã sửa |
|---|---|---|---|
| 1 | Spark làm việc trên volume Docker, chép qua lại ổ D: | Dữ liệu nhân đôi; ổ D: (còn 16 GB) sẽ đầy sau ~6 tuần | Đọc/ghi thẳng `D:\TrafficForecasting\lake`; xoá volume và `sync_lake.py` |
| 2 | Dấu vân tay ngày dùng đường dẫn tuyệt đối + thời gian sửa file | Đổi nơi chạy (laptop → máy chủ) hoặc chép lại dữ liệu là mọi ngày bị coi như mới | Dùng đường dẫn tương đối với lake + kích thước file |
| 3 | Đồng bộ cả `raw/` từ bucket về laptop | Tốn ~45% dung lượng vô ích (pipeline chỉ đọc `parsed/`) | Chỉ đồng bộ `parsed/` + `manifest/`; raw ở lại trên bucket |
| 4 | Silver/Gold và dữ liệu crawl thủ công chỉ có trên laptop | Hỏng laptop là mất 5 ngày dữ liệu không crawl lại được | Đã đẩy `manual/` (3.564 file, 842 MB, khớp từng file) lên bucket; `run_daily` tự đẩy `silver/`, `gold/` lên bucket sau mỗi lần chạy |
| 5 | Sửa Dockerfile/requirements nhưng image không được build lại | Chạy nhầm môi trường cũ | Gắn nhãn hash; tự build lại khi đổi |
| 6 | Chưa có kiểm tra tự động sau mỗi lần chạy | Lỗi logic có thể lọt vào dữ liệu cho dự báo | Thêm `validate_outputs` vào `run_daily` |

Các lỗi đã sửa trước đó trong quá trình làm: trùng cột khi join, cột `date` bị đổi kiểu, cờ nội suy không được gắn,
`greatest()` biến null thành 0 ở `congestion_here_adj`.

## 5. Đánh giá cách hợp nhất (`reports/fusion_eval.md`)

Dự báo baseline "giữ nguyên", mục tiêu là congestion TomTom đo trực tiếp, tham số học trên các ngày trước ngày kiểm tra.

| Ngày kiểm tra | Tầm | Chỉ TomTom (độ phủ / MAE / RMSE) | **Gộp mới – trọng số** (đang dùng) | Gộp cũ |
|---|---|---|---|---|
| 09/11 | 60 phút | 77,5% / 0,1187 / 0,1841 | **79,5% / 0,1149 / 0,1653** | 79,5% / 0,1167 / 0,1665 |
| 10/11 | 15 phút | 77,9% / 0,0932 / 0,1417 | **79,6% / 0,0911 / 0,1277** | 79,6% / 0,0948 / 0,1310 |
| 10/11 | 60 phút | 87,5% / 0,1149 / 0,1766 | **89,8% / 0,1095 / 0,1550** | 89,8% / 0,1117 / 0,1574 |

Hiệu chỉnh HERE về thang TomTom (10/11): thô 0,183 → cách cũ 0,131 → **cách mới 0,125** (MAE).

## 6. Dung lượng sau khi sửa

| Nơi | Nội dung | Dung lượng |
|---|---|---|
| Laptop `lake\` | bronze manual (raw 355 MB + parsed 457 MB), bronze server (raw 45 MB cũ + parsed 99 MB), silver 62 MB, gold 142 MB | 1,2 GB, **1 bản duy nhất** |
| Laptop – tăng mỗi ngày | parsed server ~0,09 GB + silver/gold ~0,03 GB | **~0,12 GB/ngày** (trước: ~0,4 GB/ngày) |
| Bucket | `landing/` 185 MB (server) · `manual/` 842 MB · `silver/` 64 MB · `gold/` 147 MB | Dữ liệu đầy đủ, chi phí ~$0,03/tháng |

## 7. Cập nhật 12/11: quy tắc ghép OSM và 2 lỗi vận hành

| # | Vấn đề | Hậu quả | Đã sửa |
|---|---|---|---|
| 7 | Quy tắc ghép chỉ tính tuyến OSM chiếm ≥ 20% đoạn | OSM chia đường dài thành nhiều tuyến ngắn -> 12% đoạn TomTom, 9% đoạn HERE (21–23% chiều dài) nằm trọn trên OSM vẫn bị loại khỏi gold | Độ phủ tính mọi tuyến khớp ≥ 45 m; gán cho tuyến ≥ 20% hoặc ≥ 100 m. Kiểm chứng chéo nguồn trên toàn bộ đoạn trước khi áp dụng (`DATA_CONTRACT.md` mục 3) |
| 8 | Đổi quy tắc ghép không làm ghép lại đoạn cũ; `run_daily` dừng sớm khi không có ngày mới nên không bao giờ tới bước ghép | Bảng ghép lẫn quy tắc cũ/mới | Lưu quy tắc vào `segment_osm_match/rules.json`; khác quy tắc hiện tại -> tự ghép lại toàn bộ và xử lý lại mọi ngày |
| 9 | `StackOverflowError` khi ghi `features_15min` lúc xử lý lại 9 ngày | Pipeline dừng ở bước cuối khi dữ liệu nhiều lên | Stack JVM driver 64 MB (`common/spark.py`) |
| 10 | Hết RAM driver khi `build_features` broadcast bảng lịch sử (14/11, 11 ngày dữ liệu) | Pipeline dừng ở bước Gold | Tắt broadcast join tự động (`spark.sql.autoBroadcastJoinThreshold = -1`): local mode chỉ có 1 JVM nên broadcast không có lợi; bước Gold còn nhanh hơn |

Kết quả (04–12/11, kiểm tra 11/11): độ phủ ghép OSM theo chiều dài 77–79% -> **98–99%**; tuyến × chiều có dữ liệu
6.745 -> 7.059; ô có cả 2 nguồn 24,6% -> 40,9%; sai số dự báo giữ nguyên trên đúng các ô cũ giảm nhẹ ở mọi tầm
(15 phút MAE 0,0707 -> 0,0694). 25/25 kiểm tra PASS.

## 8. Khuyến nghị tiếp theo

1. **Có thể xoá `lake\bronze\manual\raw` (355 MB) và `lake\bronze\server\raw` (45 MB) trên laptop**: pipeline không dùng
   raw và bản đầy đủ đã có trên bucket. Chưa xoá – chờ nhóm đồng ý.
2. **Ổ ảo Docker không tự co lại** sau khi xoá volume (`D:\DockerData\...\docker_data.vhdx` ~40 GB, phần lớn là image
   khác của máy). Muốn lấy lại dung lượng: Docker Desktop → Troubleshoot → Clean / Purge data, hoặc xoá image không dùng.
3. Bảng hiệu chỉnh và free-flow được học lại mỗi lần chạy nhưng chỉ áp cho **ngày đang xử lý**; ngày cũ giữ hệ số cũ.
   Nên chạy `.\processing\run_daily.ps1 -Full` khoảng mỗi tuần để mọi ngày dùng cùng bộ hệ số.
4. Lên lịch tự chạy (Task Scheduler, lệnh trong `processing/README.md`); về lâu dài chuyển pipeline lên máy xử lý trên
   Google Cloud (TV3) để không phụ thuộc laptop.
5. Commit code lên GitHub (`lake/`, `data_sample/` đã nằm trong `.gitignore`).
