# processing – Tiền xử lý và hợp nhất dữ liệu giao thông (TV2)

Bronze (file crawl) → Silver (làm sạch) → Gold (hợp nhất TomTom + HERE, chuỗi 15 phút, feature dự báo).
Quy tắc chi tiết: [`DATA_CONTRACT.md`](../DATA_CONTRACT.md).

## Cấu trúc

| File | Việc |
|---|---|
| `config.py` | Đường dẫn lake, ngưỡng tiền xử lý / hợp nhất (`RULES`) |
| `common/clean.py` | 10 bước tiền xử lý (hàm trên DataFrame, dùng chung batch + streaming) |
| `common/fusion.py` | Tổng hợp theo tuyến OSM, độ lệch, gộp, nội suy, 15 phút, feature |
| `ingest/import_manual_zip.py` | Nhập dữ liệu crawl thủ công từ zip vào `lake/bronze/manual` |
| `batch/bronze_to_silver.py` | `dim_segment` + `silver/segment_obs` |
| `batch/osm_match.py` | Ghép đoạn TomTom, HERE vào tuyến OSM × chiều |
| `batch/silver_to_gold.py` | Các bảng gold |
| `batch/data_quality.py` | Báo cáo chất lượng → `reports/quality/` |
| `run_daily.py` | Điều phối, tự chọn ngày mới / thay đổi (`--from-step` để chạy tiếp từ 1 bước) |
| `analysis/evaluate_fusion.py` | Đánh giá các cách gộp trên ngày giữ lại → `reports/fusion_eval.md` |
| `analysis/validate_outputs.py` | 25 kiểm tra tính đúng của Silver/Gold (tự chạy cuối `run_daily`) |
| `run_daily.ps1`, `run_daily.sh` | Đồng bộ bucket → chạy pipeline trong Docker |

## Chạy

```powershell
# Lần đầu: nhập dữ liệu thủ công (chỉ cần Python, không cần Docker)
python -m processing.ingest.import_manual_zip --zip "D:/Downloads/11-20261110T030510Z-1-001.zip" --lake lake

# Hằng ngày: đồng bộ bucket + xử lý các ngày mới (cần Docker Desktop đang chạy, gcloud đã đăng nhập)
.\processing\run_daily.ps1
.\processing\run_daily.ps1 -Full                     # xử lý lại toàn bộ (khi đổi quy tắc)
```

Đổi quy tắc tiền xử lý thì chạy lại từ silver; đổi quy tắc hợp nhất thì chạy lại từ gold:
```powershell
.\processing\run_daily.ps1 -NoSync -Full -FromStep silver
.\processing\run_daily.ps1 -NoSync -Full -FromStep gold
# đánh giá lại cách gộp
docker run --rm -v "D:\TrafficForecasting:/work" -e LAKE_DIR=/work/lake traffic-processing:latest python -m processing.analysis.evaluate_fusion
```

Lên lịch tự chạy mỗi sáng trên Windows (Task Scheduler):
```powershell
schtasks /Create /TN "TrafficDaily" /SC DAILY /ST 07:00 /TR "powershell -ExecutionPolicy Bypass -File D:\TrafficForecasting\processing\run_daily.ps1"
```

## Dùng lại trong streaming (TV3)

```python
from processing.common.clean import clean_parsed
from processing.common.fusion import aggregate_by_source, fill_tomtom_from_speed, fuse

# đọc 1 lần các bảng tham chiếu do batch học: dim_way_free_flow, dim_source_calibration, dim_source_bias, dim_osm_way
def process_batch(batch_df, batch_id):                # foreachBatch của Spark Structured Streaming
    silver = clean_parsed(batch_df, match_primary)     # batch_df: các dòng parsed đọc từ Kafka (from_json PARSED_SCHEMA)
    way_src = fill_tomtom_from_speed(aggregate_by_source(silver, match), ff_ref)
    fused = fuse(way_src, calib, resid, dim_way)       # mặc định fusion_mode = weighted
    ...                                                # ghi Elasticsearch
```

## Dùng cho dự báo (TV1)

`lake/gold/features_15min`: mỗi dòng là trạng thái 1 tuyến × chiều tại `ts_15min`, đã có sẵn mục tiêu
`target_15min`, `target_30min`, `target_60min`. Chia train/test theo thời gian (walk-forward), không trộn ngẫu nhiên.
Baseline cần vượt: dự báo = `congestion` hiện tại (xem `reports/fusion_eval.md`; ngày 11/11 MAE ~0,083 ở 15 phút
so với TomTom đo trực tiếp, ~0,066 so với `target_15min`).

Đổi quy tắc ghép OSM (các khoá `osm_*` trong `config.py`) hoặc `OSM_BBOX`: chỉ cần chạy `run_daily.ps1` như thường,
pipeline tự ghép lại toàn bộ đoạn và xử lý lại mọi ngày.

## Đọc kết quả

```python
import pandas as pd
df = pd.read_parquet("lake/gold/way_fused_5min", filters=[("date", "=", "2026-11-08")])
f15 = pd.read_parquet("lake/gold/features_15min")

# Spark lưu thời gian dạng UTC; pandas hiển thị giờ UTC -> đổi về giờ Việt Nam:
df["ts_5min"] = df["ts_5min"].dt.tz_localize("UTC").dt.tz_convert("Asia/Ho_Chi_Minh")
```
Cột `date`, `hour`, `is_peak`, `dow` đã tính theo giờ Việt Nam; chỉ cột timestamp cần đổi khi xem bằng pandas.
