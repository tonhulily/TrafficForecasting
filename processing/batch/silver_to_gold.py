"""Silver -> Gold (hợp nhất 2 nguồn, chuỗi 15 phút, feature dự báo).

Ghi (Parquet; bảng theo ngày partition theo date và chỉ ghi đè các ngày được xử lý):
  gold/way_5min_by_source    tuyến OSM × chiều × nguồn × 5 phút (số đo trực tiếp)
  gold/dim_way_free_flow     free-flow tham chiếu TomTom mỗi tuyến × chiều          (học lại trên toàn bộ lịch sử)
  gold/dim_source_calibration hệ số hiệu chỉnh HERE -> TomTom theo loại đường       (học lại trên toàn bộ lịch sử)
  gold/dim_source_bias       phần dư hiệu chỉnh từng tuyến × chiều                 (học lại trên toàn bộ lịch sử)
  gold/way_fused_5min        BẢNG CHÍNH: 1 giá trị mỗi tuyến × chiều × 5 phút (đã gộp, đã nội suy chỗ thiếu ngắn)
  gold/way_fused_15min       chuỗi đều 15 phút, kèm giá trị riêng từng nguồn
  gold/features_15min        feature + mục tiêu dự báo 15/30/60 phút
"""
import shutil
from datetime import date, timedelta
from pathlib import Path

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F

from processing.common.fusion import (aggregate_by_source, build_features, fill_tomtom_from_speed, fit_here_calibration,                                      free_flow_reference, fuse, impute, to_15min)
from processing.config import LAKE, RULES

def _p(lake: Path, *parts) -> str:
    return str(lake.joinpath("gold", *parts))

def _write_by_date(df, path: str):
    df.repartition("date").write.mode("overwrite").partitionBy("date").parquet(path)

def _write_table(spark: SparkSession, df: DataFrame, lake: Path, name: str) -> DataFrame:
    """Bảng nhỏ ghi đè toàn bộ: ghi vào thư mục tạm rồi thay (không ghi đè đúng thư mục đang đọc)."""
    tmp, final = Path(_p(lake, f"_tmp_{name}")), Path(_p(lake, name))
    df.coalesce(1).write.mode("overwrite").parquet(str(tmp))
    if final.exists():
        shutil.rmtree(final)
    tmp.rename(final)
    return spark.read.parquet(str(final))

def _existing_dates(spark: SparkSession, path: str) -> list[str]:
    if not Path(path).exists():
        return []
    return sorted(r["date"] for r in spark.read.parquet(path).select("date").distinct().collect())

def _shift(d: str, days: int) -> str:
    return (date.fromisoformat(d) + timedelta(days=days)).isoformat()

def run(spark: SparkSession, dates: list[str], lake: Path = LAKE, full: bool = False):
    silver = str(lake / "silver" / "segment_obs")
    match = spark.read.parquet(str(lake / "silver" / "segment_osm_match" / "data.parquet"))
    dim_way = spark.read.parquet(str(lake / "silver" / "dim_osm_way" / "data.parquet"))
    if full:
        dates = sorted(r["date"] for r in spark.read.parquet(silver).select("date").distinct().collect())

    # tổng hợp theo tuyến OSM cho từng nguồn (số đo trực tiếp)
    obs = spark.read.parquet(silver).filter(F.col("date").isin(dates))
    _write_by_date(aggregate_by_source(obs, match), _p(lake, "way_5min_by_source"))
    all_src = spark.read.parquet(_p(lake, "way_5min_by_source"))

    # free-flow tham chiếu TomTom -> suy congestion cho ô chỉ có tốc độ
    ff_ref = _write_table(spark, free_flow_reference(all_src), lake, "dim_way_free_flow")
    filled = fill_tomtom_from_speed(all_src, ff_ref)

    # hiệu chỉnh HERE -> thang TomTom (học trên toàn bộ lịch sử hiện có)
    calib, resid = fit_here_calibration(filled, dim_way)
    calib = _write_table(spark, calib, lake, "dim_source_calibration")
    resid = _write_table(spark, resid, lake, "dim_source_bias")
    for r in calib.orderBy(F.col("n").desc()).collect():
        print(f"  hieu chinh HERE {r['highway']:<14} c_T = {r['a']:.3f} + {r['b']:.2f} * c_H  (n={r['n']:,})")
    print(f"  free-flow tham chieu TomTom: {ff_ref.count():,} tuyen x chieu | phan du tuyen: {resid.count():,}")

    # gộp + nội suy, gắn tên đường
    names = dim_way.select("osm_way_id", F.col("name").alias("road_name"), "highway")
    fused = impute(fuse(filled.filter(F.col("date").isin(dates)), calib, resid, dim_way, RULES["fusion_mode"]))
    _write_by_date(fused.join(names, "osm_way_id", "left"), _p(lake, "way_fused_5min"))

    # chuỗi 15 phút
    f5 = spark.read.parquet(_p(lake, "way_fused_5min")).filter(F.col("date").isin(dates))
    _write_by_date(to_15min(f5), _p(lake, "way_fused_15min"))

    # feature: ngày vừa xử lý, 7 ngày sau (dùng lag tuần trước) và ngày trước (mục tiêu tương lai của nó)
    known = set(_existing_dates(spark, _p(lake, "way_fused_15min")))
    lb = RULES["feature_lookback_days"]
    feat_dates = set()
    for d in dates:
        feat_dates |= {_shift(d, i) for i in range(-1, lb + 1)}
    feat_dates = sorted(feat_dates & known)
    f15 = spark.read.parquet(_p(lake, "way_fused_15min")).filter(
        (F.col("date") >= _shift(feat_dates[0], -lb)) & (F.col("date") <= _shift(feat_dates[-1], 1)))
    _write_by_date(build_features(f15, dim_way, feat_dates), _p(lake, "features_15min"))

    for r in (spark.read.parquet(_p(lake, "way_fused_5min")).filter(F.col("date").isin(dates))
              .groupBy("date").agg(F.count("*").alias("rows"),
                                   F.countDistinct("osm_way_id", "direction").alias("ways"),
                                   F.round(F.avg(F.col("tomtom_derived").cast("double")), 3).alias("derived"),
                                   F.round(F.avg(F.col("is_imputed").cast("double")), 3).alias("imputed"))
              .orderBy("date").collect()):
        print(f"gold {r['date']}: {r['rows']:,} dong, {r['ways']:,} tuyen x chieu, "
              f"TomTom suy tu toc do {r['derived']:.1%}, noi suy {r['imputed']:.1%}")