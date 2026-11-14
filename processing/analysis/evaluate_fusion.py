"""Đánh giá các cách hợp nhất trên dữ liệu thật, không dùng dữ liệu ngày kiểm tra để học (tránh "học tủ").

  Ngày kiểm tra = ngày gần nhất có >= 100 mốc crawl (mặc định); ngày học = mọi ngày trước đó.
  A. TomTom suy congestion từ tốc độ + free-flow tham chiếu (học trên ngày học) so với congestion đo trực tiếp.
  B. Hiệu chỉnh HERE về thang TomTom: thô / trừ độ lệch (cách cũ) / tuyến tính theo loại đường / + phần dư tuyến.
  C. Dự báo baseline "giữ nguyên" (persistence): giá trị 15 phút hiện tại của từng chuỗi -> dự báo congestion
     TomTom đo trực tiếp sau 15/30/60 phút. So sánh sai số (trên tập ô chung) và độ phủ (tỉ lệ ô mục tiêu
     mà chuỗi đó có giá trị để dự báo).
Kết quả: reports/fusion_eval.md

  python -m processing.analysis.evaluate_fusion [--test-date 2026-11-09]
"""
import argparse
from pathlib import Path

from pyspark.sql import DataFrame
from pyspark.sql import functions as F

from processing.common.fusion import (WAY_KEY, _clip01, _pivot_sources, aggregate_by_source, apply_here_calibration,
                                      fill_tomtom_from_speed, fit_here_calibration, free_flow_reference, fuse)
from processing.common.spark import get_spark
from processing.config import LAKE, RULES

OUT = Path("reports/fusion_eval.md")
LEVEL = lambda c: F.when(c < 0.2, 0).when(c < 0.4, 1).when(c < 0.6, 2).otherwise(3)

def offset_bias(src_old: DataFrame) -> tuple[DataFrame, float]:
    """Cách cũ: độ lệch HERE − TomTom mỗi tuyến, co về độ lệch chung với k = 24."""
    p = _pivot_sources(src_old).filter(F.col("c_t").isNotNull() & F.col("c_h").isNotNull() & (F.col("q_h") >= 0.7))
    g = p.agg(F.avg(F.col("c_h") - F.col("c_t"))).first()[0] or 0.0
    b = (p.groupBy(*WAY_KEY).agg(F.count("*").alias("n"), F.avg(F.col("c_h") - F.col("c_t")).alias("m"))
          .withColumn("bias", (F.col("n") * F.col("m") + 24 * g) / (F.col("n") + 24)).select(*WAY_KEY, "bias"))
    return b, float(g)

def to15(df: DataFrame, col: str, name: str) -> DataFrame:
    ts15 = F.timestamp_seconds(F.floor(F.unix_timestamp("ts_5min") / 900) * 900)
    return (df.filter(F.col(col).isNotNull()).withColumn("ts_15min", ts15)
              .groupBy(*WAY_KEY, "ts_15min").agg(F.avg(col).alias(name)))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--test-date")
    a = ap.parse_args()
    spark = get_spark("evaluate-fusion")
    spark.sparkContext.setLogLevel("ERROR")
    silver = spark.read.parquet(str(LAKE / "silver" / "segment_obs"))
    match = spark.read.parquet(str(LAKE / "silver" / "segment_osm_match" / "data.parquet"))
    dim_way = spark.read.parquet(str(LAKE / "silver" / "dim_osm_way" / "data.parquet"))

    slots = {r["date"]: r["n"] for r in silver.groupBy("date").agg(F.countDistinct("ts_5min").alias("n")).collect()}
    test = a.test_date or max(d for d, n in slots.items() if n >= 100)
    train = sorted(d for d in slots if d < test)
    print(f"Ngay hoc: {train} | ngay kiem tra: {test}")
    obs = silver.filter(F.col("date").isin(train + [test]))
    src_new = aggregate_by_source(obs, match).cache()
    src_old = aggregate_by_source(obs, match, {**RULES, "here_hist_weight": 0.3}).cache()
    is_train, is_test = F.col("date").isin(train), F.col("date") == test
    md = ["# Đánh giá cách hợp nhất TomTom + HERE", "",
          f"Học tham số trên {train[0]} → {train[-1]}, kiểm tra trên **{test}** (không dùng để học).", ""]

    ff_ref = free_flow_reference(src_new.filter(is_train))
    t = (src_new.filter(is_test & (F.col("source") == "tomtom") & F.col("free_flow_kmh").isNotNull())
         .join(ff_ref, WAY_KEY)
         .withColumn("d", _clip01(1 - F.col("speed_kmh") / F.col("ff_ref_kmh"))))
    ra = t.agg(F.count("*").alias("n"), F.avg(F.abs(F.col("d") - F.col("congestion"))).alias("mae"),
               F.avg((F.abs(F.col("d") - F.col("congestion")) < 0.1).cast("double")).alias("p01"),
               F.corr("d", "congestion").alias("r")).first()
    md += ["## A. TomTom: suy congestion từ tốc độ", "",
           "Trên các ô có cả 2 layer (biết congestion thật), suy congestion = 1 − tốc độ / free-flow tham chiếu.", "",
           "| Số ô | MAE | Sai < 0.1 | Tương quan |", "|---|---|---|---|",
           f"| {ra['n']:,} | {ra['mae']:.3f} | {ra['p01']:.1%} | {ra['r']:.3f} |", ""]

    filled = fill_tomtom_from_speed(src_new, ff_ref).cache()
    calib, resid = fit_here_calibration(filled.filter(is_train), dim_way)
    calib, resid = calib.cache(), resid.cache()
    bias, g = offset_bias(src_old.filter(is_train))
    pt = (_pivot_sources(src_new.filter(is_test))
          .filter(F.col("c_t").isNotNull() & F.col("c_h").isNotNull() & (F.col("q_h") >= 0.7))
          .join(dim_way.select("osm_way_id", "highway"), "osm_way_id", "left"))
    pt = apply_here_calibration(pt, calib, resid).join(bias, WAY_KEY, "left") \
        .withColumn("c_h_off", _clip01(F.col("c_h") - F.coalesce("bias", F.lit(g))))
    md += ["## B. Hiệu chỉnh HERE về thang TomTom (ô có cả 2 nguồn, HERE real-time)", "",
           "| Cách | MAE so với TomTom | Cùng mức 4 bậc |", "|---|---|---|"]
    for name, c in (("HERE thô", "c_h"), ("Trừ độ lệch từng tuyến (cách cũ)", "c_h_off"),
                    ("Tuyến tính theo loại đường", "c_h_lin"), ("Tuyến tính + phần dư tuyến (cách mới)", "c_h_adj")):
        r = pt.agg(F.avg(F.abs(F.col(c) - F.col("c_t"))).alias("mae"),
                   F.avg((LEVEL(F.col(c)) == LEVEL(F.col("c_t"))).cast("double")).alias("lv")).first()
        md.append(f"| {name} | {r['mae']:.3f} | {r['lv']:.1%} |")
    md.append("")

    test_src_new, test_src_old = filled.filter(is_test), src_old.filter(is_test)
    p_old = (_pivot_sources(test_src_old).join(bias, WAY_KEY, "left")
             .withColumn("c_h_off", _clip01(F.col("c_h") - F.coalesce("bias", F.lit(g)))))
    qt, qh = F.coalesce("q_t", F.lit(0.0)), F.coalesce("q_h", F.lit(0.0))
    p_old = p_old.withColumn("old", F.when(F.col("c_t").isNotNull() & F.col("c_h_off").isNotNull(),
                                           (F.col("c_t") * qt + F.col("c_h_off") * qh) / (qt + qh))
                             .otherwise(F.coalesce("c_t", "c_h_off")))
    fw = fuse(test_src_new, calib, resid, dim_way, "weighted")
    fp = fuse(test_src_new, calib, resid, dim_way, "priority")
    pn = _pivot_sources(test_src_new)
    series = {
        "Chỉ TomTom (đo trực tiếp)": to15(pn.filter(~F.col("t_derived")), "c_t", "v"),
        "Chỉ TomTom + suy từ tốc độ": to15(pn, "c_t", "v"),
        "Chỉ HERE (thô)": to15(pn, "c_h", "v"),
        "Gộp cũ (trọng số, HERE lịch sử 0.3, trừ độ lệch)": to15(p_old, "old", "v"),
        "Gộp mới – trọng số": to15(fw, "congestion_fused", "v"),
        "Gộp mới – ưu tiên TomTom": to15(fp, "congestion_fused", "v"),
    }
    target = to15(pn.filter(~F.col("t_derived")), "c_t", "y")
    md += ["## C. Dự báo baseline giữ nguyên (persistence)", "",
           "Mục tiêu: congestion TomTom đo trực tiếp (trung bình 15 phút) sau h phút. Dự báo = giá trị hiện tại của chuỗi.",
           "**Độ phủ** = tỉ lệ ô mục tiêu mà chuỗi có giá trị để dự báo. **MAE chung** tính trên các ô mọi chuỗi đều có.", ""]
    for h in RULES["target_horizons_min"]:
        y = target.withColumn("ts_15min", F.timestamp_seconds(F.unix_timestamp("ts_15min") - 60 * h))
        j = y
        for i, (name, s) in enumerate(series.items()):
            j = j.join(s.withColumnRenamed("v", f"v{i}"), [*WAY_KEY, "ts_15min"], "left")
        j = j.cache()
        n_all = j.count()
        common = j.dropna(subset=[f"v{i}" for i in range(len(series))])
        md += [f"### Dự báo {h} phút ({n_all:,} ô mục tiêu)", "",
               "| Chuỗi dùng để dự báo | Độ phủ | MAE (ô có giá trị) | MAE chung | RMSE chung |", "|---|---|---|---|---|"]
        for i, name in enumerate(series):
            v = F.col(f"v{i}")
            own = j.filter(v.isNotNull()).agg(F.count("*").alias("n"), F.avg(F.abs(v - F.col("y"))).alias("mae")).first()
            cm = common.agg(F.avg(F.abs(v - F.col("y"))).alias("mae"),
                            F.sqrt(F.avg((v - F.col("y")) ** 2)).alias("rmse")).first()
            md.append(f"| {name} | {own['n'] / n_all:.1%} | {own['mae']:.4f} | {cm['mae']:.4f} | {cm['rmse']:.4f} |")
        md.append("")
        j.unpersist()

    md += ["## Đọc kết quả", "",
           "- Mục tiêu là TomTom đo trực tiếp nên chuỗi \"Chỉ TomTom\" có lợi thế tự nhiên trên tập ô chung; "
           "giá trị của hợp nhất nằm ở **độ phủ** (dự báo được cả những ô TomTom vắng mặt ở thời điểm hiện tại).",
           "- Cách gộp nên chọn: MAE chung gần với \"Chỉ TomTom\" nhất trong khi độ phủ cao nhất.", ""]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))
    spark.stop()

if __name__ == "__main__":
    main()