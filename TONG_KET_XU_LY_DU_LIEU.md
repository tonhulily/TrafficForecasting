# Tổng kết xử lý dữ liệu và việc tiếp theo của TV3
## 1. Toàn cảnh

```mermaid
flowchart LR
    subgraph CRAWL["① Thu thập · đang chạy 24/7"]
        TT["TomTom<br/>flow tiles"]
        HE["HERE<br/>flow API"]
        VM["hanoi-crawler-vm<br/>e2-micro, miễn phí"]
        TT --> VM
        HE --> VM
    end

    subgraph BUCKET["② Google Cloud Storage (bucket)"]
        LAND[("landing/<br/>dữ liệu gốc")]
        SIL[("silver/<br/>đã làm sạch")]
        GOLD[("gold/<br/>đã hợp nhất")]
    end

    subgraph BATCH["③ Xử lý batch · đã xong (TV2)"]
        B1["Làm sạch<br/>10 bước"]
        B2["Ghép tuyến OSM"]
        B3["Hợp nhất 2 nguồn<br/>15 phút + feature"]
        B1 --> B2 --> B3
    end

    subgraph TODO["④ Còn phải làm (TV3, TV4)"]
        KAF["Kafka"]
        STR["Spark Streaming<br/>dùng lại code ③"]
        ES[("Elasticsearch")]
        KIB["Kibana<br/>dashboard"]
        KAF --> STR --> ES --> KIB
    end

    VM -- "đẩy mỗi giờ" --> LAND
    LAND --> B1
    B3 --> SIL
    B3 --> GOLD
    GOLD -- "dự báo (TV1)" --> FC["features_15min"]
    GOLD --> ES
    VM -. "real-time" .-> KAF

    classDef crawl fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef store fill:#fef3c7,stroke:#d97706,color:#78350f
    classDef done fill:#dcfce7,stroke:#16a34a,color:#14532d
    classDef todo fill:#fee2e2,stroke:#dc2626,color:#7f1d1d,stroke-dasharray:4 3
    class TT,HE,VM crawl
    class LAND,SIL,GOLD,FC store
    class B1,B2,B3 done
    class KAF,STR,ES,KIB todo
```

> 🟦 Thu thập · 🟨 Lưu trữ · 🟩 Đã xong · 🟥 Còn phải làm. Sơ đồ hiển thị trên GitHub; trong VS Code cần extension
> *Markdown Preview Mermaid Support*.

**Trên bucket** `gs://hanoi-traffic-data-project-1e7fe284-72ce-467c-baf` (vùng `us-central1`):

| Thư mục | Nội dung | Ai dùng |
|---|---|---|
| `landing/` | Dữ liệu crawler đẩy lên mỗi giờ | Pipeline |
| `manual/` | Dữ liệu crawl thủ công 04–09/11 (bản sao lưu) | Pipeline (đã nhập) |
| `silver/` | Đã làm sạch: 1 dòng = 1 đoạn đường × 5 phút | TV3, TV4 |
| `gold/` | Đã hợp nhất theo tuyến OSM; **`features_15min` để dự báo** | TV1, TV4 |

---

## 2. Các bước đã làm

### 2.1. Làm sạch (Bronze → Silver, `common/clean.py`)

| # | Bước | Vì sao |
|---|---|---|
| 1 | Ép kiểu, tách dòng hỏng | JSON có thể lỗi |
| 2 | Đổi đơn vị, ghép 2 layer TomTom | 2 nguồn khác đơn vị |
| 3 | Đổi sang giờ VN, làm tròn mốc 5 phút | 2 nguồn khớp thời gian |
| 4 | Loại bản ghi trùng | Crawl chồng lượt |
| 5 | Giữ `null`, không điền 0 | Thiếu dữ liệu ≠ đường thông thoáng |
| 6 | Đánh dấu HERE `confidence = 0,7` là dữ liệu lịch sử | Không phải số đo thật lúc đó |
| 7 | Gắn cờ bất thường (`is_valid`) | Đánh dấu chứ không xoá |
| 8 | Tách toạ độ ra bảng riêng | Toạ độ chiếm phần lớn dung lượng |
| 9 | Gắn tuyến OSM | Xem 2.2 |
| 10 | Tính `congestion_index` (0 thông thoáng → 1 tắc) | Thang đo chung cho 2 nguồn |

### 2.2. Ghép vào bản đồ OSM (`batch/osm_match.py`)

**Vì sao cần:** TomTom tự cắt đường theo mức tắc nên mã đoạn đổi liên tục (66.000+ mã trong 7 ngày). HERE và
TomTom cũng không có mã chung. Chỉ **tuyến OSM × chiều đi** là cố định, nên mọi thống kê và dự báo đều tính theo
tuyến OSM (`osm_way_id` + `direction`).

**Cách ghép:** cứ 15 m lấy 1 điểm dọc đoạn, tìm đường OSM gần nhất (≤ 25 m, cùng hướng). Đoạn được dùng khi
≥ 50% chiều dài nằm trên OSM.

**Kết quả:** ghép được **98–99%** chiều dài (trước khi sửa quy tắc ngày 12/11 chỉ được 77–79%).

### 2.3. Hợp nhất 2 nguồn (Silver → Gold, `common/fusion.py`)

1. Gom mỗi nguồn theo tuyến OSM × chiều × 5 phút.
2. Hiệu chỉnh HERE về thang của TomTom (HERE lệch khác nhau theo loại đường). Sai số giảm từ 0,178 xuống **0,116**.
3. Gộp 2 nguồn theo độ tin cậy. HERE lịch sử không được tính khi đã có TomTom.
4. Nội suy chỗ thiếu ≤ 15 phút (gắn cờ `is_imputed`).
5. Tạo chuỗi 15 phút và bảng feature dự báo.

| Bảng Gold | 1 dòng = | Dùng cho |
|---|---|---|
| `way_fused_5min` | tuyến × chiều × 5 phút | Thống kê, bản đồ |
| `way_fused_15min` | tuyến × chiều × 15 phút | Dashboard |
| `features_15min` | như trên + feature + `target_15/30/60min` | **Dự báo** |
| `way_5min_by_source` | như `way_fused_5min`, tách theo nguồn | Đối chiếu 2 nguồn |
| `dim_*` | Tham số học từ lịch sử | Streaming dùng lại |

### 2.4. Chạy hằng ngày và kiểm tra
- Lệnh `run_daily.ps1` (Windows) hoặc `run_daily.sh` (Linux) làm lần lượt: tải dữ liệu mới từ bucket → xử lý
  **chỉ những ngày mới** → chạy **25 kiểm tra tự động** → đẩy `silver/`, `gold/` lên bucket (ghi đè, không cộng dồn).
- Nếu có kiểm tra không đạt thì dừng, không đẩy lên bucket, lần sau tự chạy lại.
- Báo cáo chất lượng: `reports/quality/quality_report.md`.
- Hiện đang chạy trên laptop TV2, mỗi lần mất 3–5 phút.

### 2.5. Số liệu hiện tại

| Chỉ số | Giá trị |
|---|---|
| Lượt crawl | Đủ theo lịch, không mất lượt (ví dụ 13/11: 126/126) |
| Silver | 7,1 triệu dòng, 100% hợp lệ |
| Gold `features_15min` | 4,3 triệu dòng |
| Tuyến × chiều có dữ liệu | ~7.100 mỗi ngày (~2.300 km đường) |
| Ô có đủ cả 2 nguồn | ~41% |
| Mốc dự báo TV1 cần vượt (giữ nguyên giá trị hiện tại) | MAE 0,083 / 0,086 / 0,101 ở 15 / 30 / 60 phút |
| Dung lượng trên bucket | silver 99 MB, gold 286 MB |

### 2.6. Vấn đề đã gặp

| Vấn đề | Đã xử lý |
|---|---|
| Mã đoạn TomTom không ổn định | Phân tích theo tuyến OSM |
| 25–50% dữ liệu HERE là dữ liệu lịch sử | Nhận diện qua `confidence`, không tính khi đã có TomTom |
| Quy tắc ghép OSM cũ loại nhầm đoạn dài | Sửa quy tắc, kiểm chứng trên toàn bộ dữ liệu trước khi áp dụng |
| Spark lỗi khi dữ liệu nhiều lên | Tăng stack JVM, tắt broadcast join |
| Lệnh `gcloud` đôi khi bị treo | Trên Linux bọc lệnh bằng `timeout` |

---

## 3. TV3 làm tiếp

Phân công: **nền tảng lưu trữ + streaming**.

```mermaid
flowchart LR
    A["3.1 Máy xử lý trên GCP<br/>batch tự chạy mỗi sáng"] --> B["3.2 Docker Compose<br/>Kafka · Spark · ES · Kibana"]
    B --> C["3.3 Streaming<br/>thời gian thực"]
    B --> D["3.4 Nạp Gold<br/>vào Elasticsearch"]
    F["3.5 Thiết kế lưu trữ<br/>+ benchmark"]
    classDef p1 fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    classDef p2 fill:#fef3c7,stroke:#d97706,color:#78350f
    classDef p3 fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    class A,B p1
    class C,D p2
    class F p3
```

> 🟥 làm trước · 🟨 tiếp theo · 🟦 làm song song

### 3.1. Máy xử lý trên Google Cloud: batch tự chạy mỗi sáng

**Mục tiêu:** mỗi sáng máy tự bật, chạy pipeline, đẩy kết quả lên bucket rồi tự tắt. Không ai phải bấm gì, không
phụ thuộc laptop.

Máy crawler hiện tại (`e2-micro`, 1 GB RAM) không chạy nổi Spark vì cần ~6 GB RAM, nên phải tạo máy mới.

| Bước | Làm gì |
|---|---|
| 1 | Tạo lịch tự bật 06:50, tự tắt 07:40 (lịch tắt là lưới an toàn nếu job bị treo):<br/>`gcloud compute resource-policies create instance-schedule traffic-daily --region=us-central1 --vm-start-schedule="50 6 * * *" --vm-stop-schedule="40 7 * * *" --timezone=Asia/Ho_Chi_Minh` |
| 2 | Tạo máy **`processing-vm`**: `e2-standard-2` (8 GB RAM), Debian 12, ổ 30 GB, **vùng `us-central1-a`** (cùng vùng bucket, không mất phí truyền dữ liệu), gắn lịch ở bước 1, quyền `storage-rw`. |
| 3 | Cấp cho *Compute Engine Service Agent* quyền `Compute Instance Admin (v1)`; thiếu quyền này thì lịch bật/tắt không chạy. |
| 4 | Trong máy: cài Docker, `git clone` repo, tải `gs://…/manual/` về `lake/bronze/manual/`, chạy `./processing/run_daily.sh --full`. Cuối log phải có `25/25 kiem tra PASS`. |
| 5 | Tạo dịch vụ systemd chạy khi máy khởi động: `run_daily.sh` → ghi log → `shutdown -h now`. Bọc các lệnh `gcloud` bằng `timeout 900` (đã gặp `gcloud` bị treo). |
| 6 | Đẩy log lên `gs://…/logs/` để cả nhóm xem kết quả mỗi sáng mà không cần vào máy. |
| 7 | Theo dõi 2–3 ngày; ổn định thì báo TV2 ngừng chạy trên laptop, để không có 2 nơi cùng ghi lên bucket. |

**Xong khi:** 3 sáng liên tiếp máy tự chạy, `gold/` trên bucket có dữ liệu hôm trước, máy tự tắt.

### 3.2. Docker Compose: Kafka, Spark, Elasticsearch, Kibana

| Dịch vụ | Để làm gì | Image gợi ý | RAM |
|---|---|---|---|
| Kafka (1 node, KRaft) | Nhận dữ liệu crawler gửi liên tục, giữ lại cho Spark lấy dần | `apache/kafka` | ~1 GB |
| Spark Streaming | Xử lý dữ liệu từ Kafka mỗi phút bằng code của TV2 | image `traffic-processing` có sẵn | ~2–3 GB |
| Elasticsearch | Lưu kết quả để dashboard truy vấn nhanh | `elasticsearch:8.x` (single-node, `ES_JAVA_OPTS=-Xms1g -Xmx1g`) | ~2 GB |
| Kibana | Dashboard, bản đồ (TV4 làm phần dashboard) | `kibana:8.x` | ~1 GB |

Tổng ~6–7 GB, vừa máy 8 GB. Không chạy batch cùng lúc với streaming: batch chạy sớm, streaming bật sau.

**Xong khi:** `docker compose up` bật đủ dịch vụ, Kibana mở được từ trình duyệt qua tunnel SSH.

### 3.3. Streaming thời gian thực

```mermaid
flowchart LR
    CR["Crawler<br/>(TV1: thêm producer)"] -- "mỗi dòng parsed = 1 message JSON" --> K[("Kafka<br/>traffic.parsed")]
    K --> S["Spark Structured Streaming<br/>trigger 1 phút"]
    REF[("lake/silver, lake/gold<br/>bảng tham chiếu")] -. "đọc 1 lần / ngày" .-> S
    S --> ES[("Elasticsearch<br/>traffic-live")]
    ES --> KB["Kibana<br/>bản đồ live"]
    classDef a fill:#dbeafe,stroke:#2563eb,color:#1e3a8a
    classDef b fill:#fef3c7,stroke:#d97706,color:#78350f
    classDef c fill:#fee2e2,stroke:#dc2626,color:#7f1d1d
    class CR a
    class K,REF,ES b
    class S,KB c
```

**Nguyên tắc: không viết lại logic xử lý.** Viết `processing/streaming/stream_traffic.py`, gọi lại các hàm batch đã
kiểm chứng để kết quả streaming khớp với batch:

```python
from pyspark.sql import functions as F
from processing.common.schema import PARSED_SCHEMA
from processing.common.clean import clean_parsed
from processing.common.fusion import aggregate_by_source, fill_tomtom_from_speed, fuse

# bảng tham chiếu do batch tạo, đọc từ lake: segment_osm_match (match), match_primary,
# dim_osm_way, dim_way_free_flow (ff_ref), dim_source_calibration (calib), dim_source_bias (resid)
def process_batch(df, batch_id):
    silver = clean_parsed(df, match_primary)
    fused = fuse(fill_tomtom_from_speed(aggregate_by_source(silver, match), ff_ref), calib, resid, dim_way)
    # ghi Elasticsearch, _id = osm_way_id-direction-ts_5min

(spark.readStream.format("kafka").option("subscribe", "traffic.parsed").load()
      .select(F.from_json(F.col("value").cast("string"), PARSED_SCHEMA).alias("r")).select("r.*")
      .writeStream.foreachBatch(process_batch)
      .option("checkpointLocation", "lake/_checkpoints/stream_traffic")
      .trigger(processingTime="1 minute").start())
```

| Điểm cần lưu ý | Cách làm |
|---|---|
| Định dạng message | Giống hệt 1 dòng trong file `parsed/` (schema `PARSED_SCHEMA`). Chốt với TV1 trước khi viết producer |
| Đoạn TomTom mới chưa ghép OSM | Bị bỏ qua. Đã đo: chỉ 0,5–1,3% quan sát mỗi ngày (HERE ~0%) nên chấp nhận được; batch sáng hôm sau bổ sung |
| Bản ghi trùng | Khoá `source + tile_type + seg_key + ts_5min`, watermark 30 phút (HERE trễ ~1,5 phút) |
| Chạy lại sinh trùng trong Elasticsearch | Đặt `_id` cố định như trên, ghi đè thay vì thêm mới |
| Bảng tham chiếu cũ dần | Đọc lại sau mỗi lần batch sáng chạy xong |
| Kafka hoặc Spark sập | Không mất dữ liệu: crawler vẫn đẩy file lên bucket; checkpoint giúp chạy tiếp đúng chỗ |
| Giờ | Lưu UTC, Kibana hiển thị giờ VN |

**Xong khi:** crawler chạy xong 1 lượt thì trong vòng 2 phút Kibana hiện dữ liệu mới, và giá trị trùng với batch
của cùng mốc giờ.

### 3.4. Nạp Gold vào Elasticsearch (cùng TV4)

| Index | Nguồn | Khi nào nạp | Dùng cho |
|---|---|---|---|
| `traffic-live` | Streaming (3.3) | Liên tục, giữ 7 ngày (ILM) | Bản đồ live |
| `traffic-15min` | `gold/way_fused_15min` | Sau mỗi lần batch, chỉ các ngày vừa xử lý | Thống kê theo giờ × thứ |
| `roads` | `silver/dim_osm_way` (`coords_json` → `geo_shape`) | 1 lần (nạp lại khi OSM đổi) | Vẽ tuyến trên bản đồ |

- Viết 1 script nạp (pandas + thư viện `elasticsearch` bulk, hoặc Spark + `elasticsearch-spark`), chạy cuối `run_daily.sh`.
- **Chốt mapping với TV4 trước khi nạp:** `ts` kiểu `date` (UTC), `congestion` kiểu `float`, `osm_way_id` kiểu
  `keyword`, `location` kiểu `geo_shape`.

### 3.5. Thiết kế lưu trữ và benchmark

**Thiết kế:** cấu trúc bucket ở mục 1 đã chạy ổn. Cần mô tả lại trong báo cáo kèm lý do chọn từng thành phần:

| Thành phần | Lý do chọn |
|---|---|
| Ba tầng bronze / silver / gold | Giữ dữ liệu gốc; xử lý sai thì chạy lại, không phải crawl lại |
| Phân vùng `source=/date=/hour=` | Truy vấn 1 ngày chỉ đọc đúng thư mục ngày đó |
| Parquet nén zstd | Lưu dạng cột nên nén tốt, đọc nhanh |
| Đẩy lên bucket kiểu ghi đè | Dung lượng bucket không phình theo số lần chạy |

**Benchmark** (dữ liệu 1 ngày và 1 tuần), đo dung lượng và thời gian:

| Định dạng | A: 1 ngày, cả thành phố | B: 1 tuyến, cả tuần | C: trung bình theo giờ |
|---|---|---|---|
| JSON.gz (`parsed/`) | | | |
| Parquet không phân vùng | | | |
| Parquet phân vùng theo ngày (đang dùng) | | | |
| Parquet zstd vs snappy | | | |

---

## 4. Máy chủ và chi phí

| Máy | Cấu hình | Chi phí (trừ credit) |
|---|---|---|
| `hanoi-crawler-vm` (đang chạy) | e2-micro, 1 GB RAM, `us-central1` | **Miễn phí** (Always Free, mỗi tài khoản chỉ 1 máy) |
| `processing-vm` tự bật/tắt (3.1) | e2-standard-2, 8 GB RAM, ổ 30 GB | **~$2/tháng**: ổ đĩa ~$1,2 (tính cả khi tắt) + máy chạy ~20 phút/ngày ~$0,7 |
| `processing-vm` bật cả ngày (demo streaming) | như trên | ~$1,7 cho mỗi ngày bật |

Chạy trên laptop thì miễn phí, nhưng laptop phải bật, chiếm dung lượng ổ (~1,7 GB, tăng ~0,13 GB/ngày), cả nhóm
phụ thuộc 1 máy và không làm được streaming. Vì vậy cần chuyển lên `processing-vm`.