"""Tiền xử lý Bronze -> Silver (mục 8.1 kế hoạch, quy tắc chi tiết trong DATA_CONTRACT.md).

Mọi hàm nhận và trả về Spark DataFrame, không đọc/ghi file, nên dùng chung được cho:
  - batch: processing/batch/bronze_to_silver.py
  - streaming: gọi clean_parsed(df) trong foreachBatch của Spark Structured Streaming (TV3).

Thứ tự chạy: 1 ép kiểu -> 3 thời gian -> 4 loại trùng -> 2 đơn vị + ghép layer TomTom -> 5 giá trị thiếu
-> 6 độ tin cậy -> 7 bất thường -> 8 tách hình học -> 9 gắn OSM -> 10 biến dẫn xuất.
(Loại trùng phải chạy trước khi ghép 2 layer TomTom.)
"""
from pyspark.sql import DataFrame, SparkSession, Window
from pyspark.sql import functions as F

from processing.common.schema import PARSED_SCHEMA
from processing.config import RULES

SILVER_COLUMNS = [
    "source", "seg_key", "ts_5min", "date", "hour", "run_id", "fetch_ts_utc",
    "speed_kmh", "free_flow_kmh", "rel_speed", "congestion_index", "level",
    "is_valid", "invalid_reason", "is_closed", "is_realtime", "confidence", "jam_factor",
    "length_m", "road_class", "region_id", "coverage", "has_rel", "has_abs", "source_updated",
    "osm_way_id", "direction", "osm_name", "highway",
]

def read_parsed(spark: SparkSession, files: list[str]) -> DataFrame:
    """Đọc danh sách file parsed *.jsonl.gz. recursiveFileLookup tắt việc suy partition từ đường dẫn,
    vì đường dẫn có source=... trùng tên với cột source trong dữ liệu."""
    return (spark.read.schema(PARSED_SCHEMA)
            .option("mode", "PERMISSIVE")
            .option("columnNameOfCorruptRecord", "_corrupt_record")
            .option("recursiveFileLookup", "true")
            .json(files))

def step1_cast(df: DataFrame) -> DataFrame:
    return (df.filter(F.col("_corrupt_record").isNull() & F.col("seg_key").isNotNull())
            .withColumn("ts_slot", F.col("ts_slot").cast("timestamp"))
            .withColumn("fetch_ts_utc", F.col("fetch_ts_utc").cast("timestamp"))
            .withColumn("source_updated", F.col("source_updated").cast("timestamp"))
            .withColumn("source", F.lower(F.trim("source")))
            .withColumn("tile_type", F.lower(F.col("tile_type"))))

def step3_time(df: DataFrame) -> DataFrame:
    sec = RULES["slot_minutes"] * 60
    ts5 = F.timestamp_seconds(F.floor(F.unix_timestamp("ts_slot") / sec) * sec)
    return (df.withColumn("ts_5min", ts5)
            .withColumn("date", F.date_format("ts_5min", "yyyy-MM-dd"))
            .withColumn("hour", F.hour("ts_5min")))

def step4_dedupe(df: DataFrame) -> DataFrame:
    """Khoá: source + tile_type + seg_key + ts_5min. Giữ bản lấy về muộn nhất (fetch_ts_utc lớn nhất)."""
    w = Window.partitionBy("source", F.coalesce("tile_type", F.lit("-")), "seg_key", "ts_5min") \
        .orderBy(F.col("fetch_ts_utc").desc_nulls_last())
    return df.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")

def step2_units(df: DataFrame) -> DataFrame:
    """Đưa 2 nguồn về 1 schema. HERE: crawler đã đổi m/s -> km/h. TomTom: ghép layer relative (tỉ lệ)
    với absolute (km/h) theo seg_key + ts_5min, suy ra free-flow = speed / rel."""
    key = ["seg_key", "ts_5min"]
    tt = df.filter(F.col("source") == "tomtom")
    rel = tt.filter(F.col("tile_type") == "relative").select(
        *key, F.col("relative_speed").alias("rel_speed"), F.col("road_closure").alias("closure_rel"),
        F.col("run_id").alias("run_rel"), F.col("fetch_ts_utc").alias("fetch_rel"),
        F.col("length_m").alias("len_rel"), F.col("road_category").alias("cat_rel"),
        F.col("region_id").alias("reg_rel"), F.col("extra").getItem("traffic_road_coverage").alias("cov_rel"),
        F.lit(True).alias("has_rel"))
    ab = tt.filter(F.col("tile_type") == "absolute").select(
        *key, F.col("speed_kmh"), F.col("road_closure").alias("closure_abs"),
        F.col("run_id").alias("run_abs"), F.col("fetch_ts_utc").alias("fetch_abs"),
        F.col("length_m").alias("len_abs"), F.col("road_category").alias("cat_abs"),
        F.col("region_id").alias("reg_abs"), F.col("extra").getItem("traffic_road_coverage").alias("cov_abs"),
        F.lit(True).alias("has_abs"))
    min_rel = RULES["min_rel_for_free_flow"]
    tomtom = (rel.join(ab, key, "full_outer")
              .select(
                  F.lit("tomtom").alias("source"), *key,
                  F.coalesce("run_rel", "run_abs").alias("run_id"),
                  F.greatest("fetch_rel", "fetch_abs").alias("fetch_ts_utc"),
                  "speed_kmh",
                  F.when((F.col("rel_speed") >= min_rel) & F.col("speed_kmh").isNotNull(),
                         F.col("speed_kmh") / F.col("rel_speed")).alias("free_flow_kmh"),
                  "rel_speed",
                  (F.coalesce("closure_rel", F.lit(False)) | F.coalesce("closure_abs", F.lit(False))).alias("road_closure"),
                  F.lit(None).cast("string").alias("traversability"),
                  F.lit(None).cast("double").alias("confidence"),
                  F.lit(None).cast("double").alias("jam_factor"),
                  F.coalesce("len_abs", "len_rel").alias("length_m"),
                  F.coalesce("cat_abs", "cat_rel").alias("road_class"),
                  F.coalesce("reg_abs", "reg_rel").alias("region_id"),
                  F.coalesce("cov_abs", "cov_rel").alias("coverage"),
                  F.coalesce("has_rel", F.lit(False)).alias("has_rel"),
                  F.coalesce("has_abs", F.lit(False)).alias("has_abs"),
                  F.lit(None).cast("timestamp").alias("source_updated")))
    here = (df.filter(F.col("source") == "here")
            .select(
                "source", *key, "run_id", "fetch_ts_utc", "speed_kmh", "free_flow_kmh",
                F.col("relative_speed").alias("rel_speed"), "road_closure", "traversability",
                "confidence", "jam_factor", "length_m",
                F.concat(F.lit("FC"), F.col("functional_class").cast("string")).alias("road_class"),
                "region_id", F.lit(None).cast("string").alias("coverage"),
                F.lit(None).cast("boolean").alias("has_rel"), F.lit(None).cast("boolean").alias("has_abs"),
                "source_updated"))
    out = tomtom.unionByName(here)
    return (out.withColumn("date", F.date_format("ts_5min", "yyyy-MM-dd"))
               .withColumn("hour", F.hour("ts_5min")))

def step5_missing(df: DataFrame) -> DataFrame:
    """Giữ null, không điền 0. Đường đóng (road_closure hoặc traversability = closed) -> is_closed."""
    return df.withColumn("is_closed", F.coalesce("road_closure", F.lit(False)) |
                         (F.coalesce("traversability", F.lit("")) == "closed"))

def step6_confidence(df: DataFrame) -> DataFrame:
    """HERE: confidence > 0.7 là real-time, = 0.7 là dữ liệu lịch sử. TomTom không có confidence -> true."""
    th = RULES["here_realtime_min_conf"]
    return df.withColumn("is_realtime", F.when(F.col("source") == "here",
                                               F.coalesce(F.col("confidence") > th, F.lit(False)))
                         .otherwise(F.lit(True)))

def step7_anomalies(df: DataFrame) -> DataFrame:
    vmax, rmax = RULES["max_speed_kmh"], RULES["max_rel_speed"]
    reasons = F.concat_ws(",",
        F.when((F.col("speed_kmh") < 0) | (F.col("speed_kmh") > vmax), F.lit("speed_out_of_range")),
        F.when(F.col("free_flow_kmh") <= 0, F.lit("free_flow_nonpositive")),
        F.when((F.col("rel_speed") < 0) | (F.col("rel_speed") > rmax), F.lit("rel_out_of_range")),
        F.when(F.col("rel_speed").isNull() & F.col("speed_kmh").isNull() & ~F.col("is_closed"), F.lit("no_measure")),
        F.when(F.col("length_m").isNull() | (F.col("length_m") <= 0), F.lit("bad_length")))
    return (df.withColumn("invalid_reason", F.when(reasons == "", None).otherwise(reasons))
              .withColumn("is_valid", F.col("invalid_reason").isNull()))

def step8_drop_geometry(df: DataFrame) -> DataFrame:
    """Hình học lưu 1 lần trong silver/dim_segment (segment_dim), bảng sự kiện chỉ giữ seg_key."""
    return df.drop("coords")

def step9_attach_osm(df: DataFrame, match_primary: DataFrame | None) -> DataFrame:
    """Gắn tuyến OSM chính (chiếm nhiều chiều dài nhất) của mỗi đoạn. Gold dùng bảng ghép đầy đủ (nhiều tuyến)."""
    if match_primary is None:
        return (df.withColumn("osm_way_id", F.lit(None).cast("long"))
                  .withColumn("direction", F.lit(None).cast("int"))
                  .withColumn("osm_name", F.lit(None).cast("string"))
                  .withColumn("highway", F.lit(None).cast("string")))
    m = match_primary.select("source", "seg_key", "osm_way_id", "direction", "osm_name", "highway")
    return df.join(m, ["source", "seg_key"], "left")

def level_col(c):
    t1, t2, t3 = RULES["level_thresholds"]
    n = RULES["level_names"]
    return (F.when(c.isNull(), None).when(c < t1, n[0]).when(c < t2, n[1]).when(c < t3, n[2]).otherwise(n[3]))

def step10_derive(df: DataFrame) -> DataFrame:
    # least() của Spark bỏ qua NULL: thiếu rel_speed (TomTom chỉ có tốc độ) sẽ thành 1 - 1.0 = 0 ("Thoáng") nếu không chặn.
    # Để trống để Gold suy từ tốc độ (fill_tomtom_from_speed).
    cong = (F.when(F.col("is_closed"), F.lit(1.0))
             .when(F.col("is_valid") & F.col("rel_speed").isNotNull(), 1 - F.least(F.col("rel_speed"), F.lit(1.0))))
    return (df.withColumn("congestion_index", F.round(cong, 4))
              .withColumn("level", level_col(F.col("congestion_index")))
              .withColumn("rel_speed", F.round("rel_speed", 4))
              .withColumn("free_flow_kmh", F.round("free_flow_kmh", 2)))

def clean_parsed(df: DataFrame, match_primary: DataFrame | None = None) -> DataFrame:
    """Parsed (bronze) -> silver/segment_obs."""
    df = step4_dedupe(step3_time(step1_cast(df)))
    df = step2_units(df)
    df = step7_anomalies(step6_confidence(step5_missing(df)))
    df = step10_derive(step9_attach_osm(step8_drop_geometry(df), match_primary))
    return df.select(*SILVER_COLUMNS)

def segment_dim(parsed: DataFrame) -> DataFrame:
    """Bảng hình học: mỗi (source, seg_key) 1 dòng. Dùng cho bước 8 và ghép OSM."""
    df = step3_time(step1_cast(parsed))
    return (df.groupBy("source", "seg_key")
              .agg(F.first("coords", ignorenulls=True).alias("coords"),
                   F.first("length_m", ignorenulls=True).alias("length_m"),
                   F.first(F.coalesce(F.col("road_category"),
                                      F.concat(F.lit("FC"), F.col("functional_class").cast("string"))),
                           ignorenulls=True).alias("road_class"),
                   F.first("road_type", ignorenulls=True).alias("road_type"),
                   F.first("road_name", ignorenulls=True).alias("road_name"),
                   F.first(F.coalesce("olr", "openlr"), ignorenulls=True).alias("olr"),
                   F.first("region_id", ignorenulls=True).alias("region_id"),
                   F.min("ts_5min").alias("first_seen"),
                   F.max("ts_5min").alias("last_seen"))
              .withColumn("coords_json", F.to_json("coords"))
              .drop("coords"))