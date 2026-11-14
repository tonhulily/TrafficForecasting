"""Bronze (parsed *.jsonl.gz) -> Silver.

  build_dim_segment : cập nhật lake/silver/dim_segment (hình học mỗi seg_key, phục vụ ghép OSM)
  run               : tiền xử lý 10 bước (common/clean.py) -> lake/silver/segment_obs (partition source, date)
                      + thống kê từng ngày -> lake/_stats/silver/date=YYYY-MM-DD.json (cho báo cáo chất lượng)
Chỉ xử lý các ngày được truyền vào (run_daily.py chọn các ngày có file bronze mới hoặc thay đổi).
"""

import hashlib
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path

from pyspark import StorageLevel
from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from processing.common.clean import clean_parsed, read_parsed, segment_dim, step1_cast, step3_time, step4_dedupe
from processing.config import BRONZE_ROOTS, LAKE

DATE_RE = re.compile(r"date=(\d{4}-\d{2}-\d{2})")

def list_parsed(lake: Path = LAKE) -> dict[str, list[Path]]:
    """Mọi file parsed của tất cả nguồn bronze, gom theo ngày (ngày trong đường dẫn date=...)."""
    out = defaultdict(list)
    for root in BRONZE_ROOTS:
        for f in (lake / root / "parsed").glob("source=*/date=*/hour=*/*.jsonl.gz"):
            out[DATE_RE.search(f.as_posix()).group(1)].append(f)
    return dict(sorted(out.items()))


def fingerprint(files: list[Path], lake: Path = LAKE) -> str:
    """Dấu vân tay của 1 ngày: đường dẫn tương đối với lake + kích thước của từng file.
    Không dùng đường dẫn tuyệt đối hay thời gian sửa file, để đổi nơi chạy (laptop, Docker, máy chủ)
    hoặc chép lại dữ liệu không làm mọi ngày bị coi là thay đổi."""
    h = hashlib.sha1()
    for f in sorted(files):
        h.update(f"{f.relative_to(lake).as_posix()}|{f.stat().st_size}\n".encode())
    return h.hexdigest()

def _swap_dir(tmp: Path, final: Path):
    if final.exists():
        shutil.rmtree(final)
    tmp.rename(final)

def build_dim_segment(spark: SparkSession, parsed: DataFrame, lake: Path = LAKE):
    """Gộp hình học mới vào dim_segment (giữ first_seen nhỏ nhất, last_seen lớn nhất)."""
    final = lake / "silver" / "dim_segment"
    new = segment_dim(parsed)
    if final.exists():
        old = spark.read.parquet(str(final))
        new = (old.unionByName(new)
                  .groupBy("source", "seg_key")
                  .agg(*[F.first(c, ignorenulls=True).alias(c) for c in
                         ("length_m", "road_class", "road_type", "road_name", "olr", "region_id", "coords_json")],
                       F.min("first_seen").alias("first_seen"), F.max("last_seen").alias("last_seen")))
    tmp = lake / "silver" / "_tmp_dim_segment"
    new.coalesce(4).write.mode("overwrite").parquet(str(tmp))
    _swap_dir(tmp, final)
    n = spark.read.parquet(str(final)).groupBy("source").count().collect()
    print("dim_segment:", {r["source"]: r["count"] for r in n})

def load_match_primary(spark: SparkSession, lake: Path = LAKE) -> DataFrame | None:
    """Tuyến OSM chính của mỗi đoạn (is_primary) kèm tên đường và loại đường OSM."""
    mp = lake / "silver" / "segment_osm_match" / "data.parquet"
    wp = lake / "silver" / "dim_osm_way" / "data.parquet"
    if not mp.exists() or not wp.exists():
        return None
    m = spark.read.parquet(str(mp)).filter("is_primary AND seg_matched AND osm_way_id IS NOT NULL")
    w = spark.read.parquet(str(wp)).select("osm_way_id", F.col("name").alias("osm_name"), "highway")
    return (m.join(w, "osm_way_id", "left")
             .select("source", "seg_key", F.col("osm_way_id").cast("long"), F.col("direction").cast("int"),
                     "osm_name", "highway"))

def read_dates(spark: SparkSession, files_by_date: dict[str, list[Path]], dates: list[str]) -> DataFrame:
    files = [str(f) for d in dates for f in files_by_date.get(d, [])]
    return read_parsed(spark, files).persist(StorageLevel.DISK_ONLY)

def write_stats(parsed: DataFrame, dates: list[str], lake: Path = LAKE):
    """Số dòng đọc được, dòng lỗi, dòng sau loại trùng theo ngày × nguồn × layer."""
    base = step3_time(step1_cast(parsed))
    corrupt = parsed.filter(F.col("_corrupt_record").isNotNull()).count()
    key = ["date", "source", F.coalesce("tile_type", F.lit("-")).alias("layer")]
    read = {(r["date"], r["source"], r["layer"]): r["n"] for r in base.groupBy(*key).agg(F.count("*").alias("n")).collect()}
    dedup = {(r["date"], r["source"], r["layer"]): r["n"]
             for r in step4_dedupe(base).groupBy(*key).agg(F.count("*").alias("n")).collect()}
    out_dir = lake / "_stats" / "silver"
    out_dir.mkdir(parents=True, exist_ok=True)
    for d in dates:
        layers = {f"{s}/{l}": {"rows_read": n, "rows_after_dedupe": dedup.get((dd, s, l), 0),
                               "duplicates_removed": n - dedup.get((dd, s, l), 0)}
                  for (dd, s, l), n in read.items() if dd == d}
        (out_dir / f"date={d}.json").write_text(json.dumps(
            {"date": d, "corrupt_rows_in_batch": corrupt, "layers": layers}, indent=1), encoding="utf-8")

def run(spark: SparkSession, parsed: DataFrame, dates: list[str], lake: Path = LAKE):
    write_stats(parsed, dates, lake)
    silver = clean_parsed(parsed, load_match_primary(spark, lake)).filter(F.col("date").isin(dates))
    (silver.repartition("source", "date")
           .write.mode("overwrite").partitionBy("source", "date")
           .parquet(str(lake / "silver" / "segment_obs")))
    summary = (spark.read.parquet(str(lake / "silver" / "segment_obs"))
                    .filter(F.col("date").isin(dates))
                    .groupBy("date", "source").agg(F.count("*").alias("rows"),
                                                    F.round(F.avg(F.col("is_valid").cast("double")), 3).alias("valid"))
                    .orderBy("date", "source").collect())
    for r in summary:
        print(f"silver {r['date']} {r['source']:<6} {r['rows']:>9,} dong, hop le {r['valid']:.1%}")