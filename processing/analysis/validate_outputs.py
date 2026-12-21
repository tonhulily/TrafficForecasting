"""Kiểm tra tính đúng của Silver/Gold (chạy sau pipeline). Mỗi kiểm tra in PASS/FAIL và số dòng vi phạm.

  python -m processing.analysis.validate_outputs
Thoát với mã 1 nếu có kiểm tra FAIL.
"""
import sys

from pyspark.sql import functions as F

from processing.common.spark import get_spark
from processing.config import LAKE

RESULTS = []

def check(name: str, n_bad: int, total: int | None = None):
    ok = n_bad == 0
    RESULTS.append((name, ok, n_bad, total))
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {n_bad:,} vi pham" + (f" / {total:,}" if total else ""))

def main():
    spark = get_spark("validate-outputs")
    spark.sparkContext.setLogLevel("ERROR")
    g = lambda *p: str(LAKE.joinpath(*p))
    s = spark.read.parquet(g("silver", "segment_obs"))
    w = spark.read.parquet(g("gold", "way_5min_by_source"))
    f5 = spark.read.parquet(g("gold", "way_fused_5min"))
    f15 = spark.read.parquet(g("gold", "way_fused_15min"))
    ft = spark.read.parquet(g("gold", "features_15min"))
    vn_date = lambda c: F.date_format(c, "yyyy-MM-dd")
    in01 = lambda c: F.col(c).isNotNull() & ((F.col(c) < 0) | (F.col(c) > 1))

    n = s.count()
    check("silver: trung khoa (source, seg_key, ts_5min)",
          n - s.select("source", "seg_key", "ts_5min").distinct().count(), n)
    check("silver: partition date khop ngay VN cua ts_5min", s.filter(F.col("date") != vn_date("ts_5min")).count())
    check("silver: ts_5min la moc 5 phut", s.filter(F.unix_timestamp("ts_5min") % 300 != 0).count())
    check("silver: congestion_index ngoai [0,1]", s.filter(in01("congestion_index")).count())
    check("silver: dong hop le khong co ca rel_speed lan toc do (tru duong dong)",
          s.filter(F.col("is_valid") & ~F.col("is_closed") & F.col("rel_speed").isNull()
                   & F.col("speed_kmh").isNull()).count())
    check("silver: dong thieu rel_speed (khong dong) phai de trong congestion_index",
          s.filter(~F.col("is_closed") & F.col("rel_speed").isNull() & F.col("congestion_index").isNotNull()).count())
    check("silver: congestion co gia tri nhung dong khong hop le",
          s.filter(~F.col("is_valid") & ~F.col("is_closed") & F.col("congestion_index").isNotNull()).count())
    check("silver: HERE real-time nhung confidence <= 0.7",
          s.filter((F.col("source") == "here") & F.col("is_realtime") & (F.col("confidence") <= 0.7)).count())

    nw = w.count()
    check("gold by_source: trung khoa (ts, tuyen, chieu, nguon)",
          nw - w.select("ts_5min", "osm_way_id", "direction", "source").distinct().count(), nw)
    check("gold by_source: congestion/quality ngoai [0,1]", w.filter(in01("congestion") | in01("quality")).count())

    n5 = f5.count()
    check("fused_5min: trung khoa (ts, tuyen, chieu)", n5 - f5.select("ts_5min", "osm_way_id", "direction").distinct().count(), n5)
    check("fused_5min: congestion_fused null hoac ngoai [0,1]",
          f5.filter(F.col("congestion_fused").isNull() | in01("congestion_fused")).count())
    check("fused_5min: o noi suy phai co n_sources = 0 va nguoc lai",
          f5.filter(F.col("is_imputed") != (F.col("n_sources") == 0)).count())
    check("fused_5min: sources khop n_sources",
          f5.filter(~F.col("is_imputed") & (((F.col("sources") == "TH") & (F.col("n_sources") != 2))
                                            | (F.col("sources").isin("T", "H") & (F.col("n_sources") != 1)))).count())
    check("fused_5min: congestion_here_adj co gia tri o o khong co HERE",
          f5.filter(F.col("congestion_here").isNull() & F.col("congestion_here_adj").isNotNull()).count())
    check("fused_5min: o chi TomTom phai bang congestion_tomtom",
          f5.filter((F.col("sources") == "T") & (F.abs(F.col("congestion_fused") - F.col("congestion_tomtom")) > 1e-3)).count())
    check("fused_5min: partition date khop ngay VN", f5.filter(F.col("date") != vn_date("ts_5min")).count())

    n15 = f15.count()
    check("fused_15min: trung khoa", n15 - f15.select("ts_15min", "osm_way_id", "direction").distinct().count(), n15)
    check("fused_15min: n_obs_5min ngoai 1..3", f15.filter((F.col("n_obs_5min") < 1) | (F.col("n_obs_5min") > 3)).count())
    check("features: so dong khop fused_15min", abs(ft.count() - n15))
    base = f15.select("osm_way_id", "direction", F.col("ts_15min").alias("t2"), F.col("congestion").alias("c2"))
    for col, sec in (("target_15min", 900), ("target_30min", 1800), ("target_60min", 3600), ("lag_1", -900),
                     ("same_time_yesterday", -86400)):
        j = (ft.filter(F.col(col).isNotNull())
               .withColumn("t2", F.timestamp_seconds(F.unix_timestamp("ts_15min") + sec))
               .join(base, ["osm_way_id", "direction", "t2"], "left"))
        check(f"features: {col} = congestion tai ts {'+' if sec > 0 else ''}{sec // 60} phut",
              j.filter(F.col("c2").isNull() | (F.abs(F.col(col) - F.col("c2")) > 1e-6)).count())
    check("features: target co gia tri du khong co du lieu tuong lai",
          ft.join(base.withColumnRenamed("t2", "_t"), [ft["osm_way_id"] == base["osm_way_id"],
                                                         ft["direction"] == base["direction"],
                                                         F.timestamp_seconds(F.unix_timestamp(ft["ts_15min"]) + 900) == F.col("_t")],
                  "left_anti").filter(F.col("target_15min").isNotNull()).count())

    fails = [r for r in RESULTS if not r[1]]
    print(f"\nTong: {len(RESULTS) - len(fails)}/{len(RESULTS)} kiem tra PASS")
    spark.stop()
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()