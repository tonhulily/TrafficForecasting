"""Hợp nhất TomTom + HERE: Silver -> Gold (mục 8.2 kế hoạch, quy tắc trong DATA_CONTRACT.md).

Các hàm chỉ biến đổi DataFrame (không đọc/ghi), dùng chung cho batch, streaming và đánh giá:
  aggregate_by_source -> free_flow_reference -> fill_tomtom_from_speed -> fit_here_calibration
  -> fuse -> impute -> to_15min -> build_features

Đặc điểm dữ liệu được xử lý ở đây (đo trên dữ liệu 04–10/11):
  - TomTom cắt đường thành đoạn theo mức giao thông; layer relative và absolute cắt khác chỗ nên ghép 2 layer
    theo tuyến OSM (không theo seg_key). Ô tuyến chỉ có tốc độ -> suy congestion từ free-flow tham chiếu.
  - HERE ~1/3 là dữ liệu lịch sử (confidence 0.7) -> trọng số 0 khi có TomTom.
  - HERE lệch TomTom khác nhau theo loại đường và theo mức tắc -> hiệu chỉnh tuyến tính theo loại đường.
"""
from pyspark.sql import DataFrame, Window
from pyspark.sql import functions as F

from processing.common.clean import level_col
from processing.config import PEAK_WINDOWS_MIN, RULES

WAY_KEY = ["osm_way_id", "direction"]
CELL = ["date", "ts_5min", *WAY_KEY]

def _wavg(value, weight):
    """Trung bình có trọng số, chỉ tính trên các dòng value không null (null nếu tổng trọng số = 0)."""
    w = F.when(value.isNotNull(), weight)
    return F.when(F.sum(w) > 0, F.sum(value * w) / F.sum(w))

def _clip01(c):
    """Kẹp về [0, 1] và GIỮ null (greatest/least của Spark bỏ qua null nên null sẽ thành 0 nếu không chặn)."""
    return F.when(c.isNull(), F.lit(None).cast("double")).otherwise(F.least(F.greatest(c, F.lit(0.0)), F.lit(1.0)))

def aggregate_by_source(obs: DataFrame, match: DataFrame, rules: dict = RULES) -> DataFrame:
    m = (match.filter(F.col("seg_matched") & F.col("osm_way_id").isNotNull())
              .select("source", "seg_key", *WAY_KEY, "share"))
    q = (F.when(F.col("source") == "tomtom", F.lit(rules["tomtom_weight"]))
          .when(F.col("is_realtime"), F.col("confidence"))
          .otherwise(F.lit(rules["here_hist_weight"])))
    x = (obs.filter(F.col("is_valid") | F.col("is_closed"))
            .drop("osm_way_id", "direction", "osm_name", "highway")
            .join(m, ["source", "seg_key"])
            .withColumn("w", F.col("length_m") * F.col("share"))
            .withColumn("q", q)
            .withColumn("wq", F.col("w") * F.col("q")))
    c = F.col("congestion_index")
    agg = (x.groupBy(*CELL, "source")
            .agg(F.coalesce(_wavg(c, F.col("wq")), _wavg(c, F.col("w"))).alias("congestion"),
                 _wavg(F.col("speed_kmh"), F.col("w")).alias("speed_kmh"),
                 _wavg(F.col("free_flow_kmh"), F.col("w")).alias("_ff_seg"),
                 F.coalesce(_wavg(F.col("q"), F.when(c.isNotNull(), F.col("w"))), F.lit(0.0)).alias("quality"),
                 (F.sum(F.when(F.col("is_realtime"), F.col("w")).otherwise(0)) / F.sum("w")).alias("realtime_share"),
                 (F.sum(F.when(F.col("is_closed"), F.col("w")).otherwise(0)) / F.sum("w")).alias("closed_share"),
                 F.sum("w").alias("covered_length_m"),
                 F.countDistinct("seg_key").alias("n_segments")))
    rel = 1 - F.col("congestion")
    ff = (F.when(F.col("source") == "here", F.col("_ff_seg"))
           .when((rel >= rules["min_rel_for_ff_ref"]) & F.col("speed_kmh").isNotNull(), F.col("speed_kmh") / rel))
    return agg.withColumn("free_flow_kmh", ff).drop("_ff_seg")

def free_flow_reference(way_src: DataFrame, rules: dict = RULES) -> DataFrame:
    """dim_way_free_flow: free-flow tham chiếu mỗi tuyến × chiều = trung vị (tốc độ / tỉ lệ) ở các mốc TomTom
    có cả 2 layer."""
    t = way_src.filter((F.col("source") == "tomtom") & F.col("free_flow_kmh").isNotNull())
    return (t.groupBy(*WAY_KEY)
             .agg(F.percentile_approx("free_flow_kmh", 0.5).alias("ff_ref_kmh"), F.count("*").alias("n_obs"))
             .filter(F.col("n_obs") >= rules["ff_ref_min_obs"]))

def fill_tomtom_from_speed(way_src: DataFrame, ff_ref: DataFrame) -> DataFrame:
    """Ô TomTom chỉ có tốc độ: congestion = 1 - speed / ff_ref, gắn congestion_derived = true."""
    j = way_src.join(ff_ref.select(*WAY_KEY, "ff_ref_kmh"), WAY_KEY, "left")
    need = (F.col("source") == "tomtom") & F.col("congestion").isNull() & F.col("speed_kmh").isNotNull() \
        & F.col("ff_ref_kmh").isNotNull()
    return (j.withColumn("congestion_derived", need)
             .withColumn("congestion", F.when(need, F.round(_clip01(1 - F.col("speed_kmh") / F.col("ff_ref_kmh")), 4))
                         .otherwise(F.col("congestion")))
             .withColumn("quality", F.when(need, F.lit(RULES["tomtom_weight"])).otherwise(F.col("quality")))
             .withColumn("free_flow_kmh", F.coalesce("free_flow_kmh", F.when(F.col("source") == "tomtom",
                                                                              F.col("ff_ref_kmh"))))
             .drop("ff_ref_kmh"))

def _pivot_sources(way_src: DataFrame) -> DataFrame:
    has_derived = "congestion_derived" in way_src.columns
    t = way_src.filter("source = 'tomtom'").select(
        *CELL, F.col("congestion").alias("c_t"), F.col("speed_kmh").alias("s_t"),
        F.col("free_flow_kmh").alias("ff_t"), F.col("quality").alias("q_t"),
        (F.col("congestion_derived") if has_derived else F.lit(False)).alias("t_derived"))
    h = way_src.filter("source = 'here'").select(
        *CELL, F.col("congestion").alias("c_h"), F.col("speed_kmh").alias("s_h"),
        F.col("free_flow_kmh").alias("ff_h"), F.col("quality").alias("q_h"))
    return t.join(h, CELL, "full_outer")

def fit_here_calibration(way_src: DataFrame, dim_way: DataFrame, rules: dict = RULES):
    lo, hi = rules["calib_slope_range"]
    p = (_pivot_sources(way_src)
         .filter(F.col("c_t").isNotNull() & F.col("c_h").isNotNull() & ~F.col("t_derived")
                 & (F.col("q_h") >= rules["calib_min_quality"]))
         .join(dim_way.select("osm_way_id", "highway"), "osm_way_id", "left"))

    def fit(df, key):
        s = df.groupBy(*key).agg(F.count("*").alias("n"), F.sum("c_h").alias("sx"), F.sum("c_t").alias("sy"),
                                 F.sum(F.col("c_h") ** 2).alias("sxx"), F.sum(F.col("c_h") * F.col("c_t")).alias("sxy"))
        b = (F.col("n") * F.col("sxy") - F.col("sx") * F.col("sy")) / (F.col("n") * F.col("sxx") - F.col("sx") ** 2)
        b = F.least(F.greatest(b, F.lit(lo)), F.lit(hi))
        return (s.withColumn("b", b).withColumn("a", (F.col("sy") - F.col("b") * F.col("sx")) / F.col("n"))
                 .select(*key, "a", "b", "n"))

    glob = fit(p.withColumn("highway", F.lit("*")), ["highway"])
    per = fit(p.filter(F.col("highway").isNotNull()), ["highway"]).filter(F.col("n") >= rules["calib_min_n"])
    calib = per.unionByName(glob)
    k = float(rules["resid_shrink_k"])
    r = (apply_here_calibration(p, calib)
         .withColumn("res", F.col("c_t") - F.col("c_h_lin"))
         .groupBy(*WAY_KEY).agg(F.count("*").alias("n_overlap"), F.avg("res").alias("mean_res"))
         .withColumn("residual", F.col("n_overlap") * F.col("mean_res") / (F.col("n_overlap") + F.lit(k)))
         .select(*WAY_KEY, "residual", "n_overlap"))
    return calib, r

def apply_here_calibration(df: DataFrame, calib: DataFrame, resid: DataFrame | None = None) -> DataFrame:
    """df cần cột c_h, highway, osm_way_id, direction. Thêm c_h_lin (theo loại đường) và c_h_adj (+ phần dư)."""
    g = calib.filter("highway = '*'").select(F.col("a").alias("_ga"), F.col("b").alias("_gb"))
    per = calib.filter("highway <> '*'").select("highway", F.col("a").alias("_a"), F.col("b").alias("_b"))
    out = df.crossJoin(F.broadcast(g)).join(F.broadcast(per), "highway", "left")
    out = out.withColumn("c_h_lin", _clip01(F.coalesce("_a", "_ga") + F.coalesce("_b", "_gb") * F.col("c_h")))
    if resid is not None:
        out = out.join(resid.select(*WAY_KEY, "residual"), WAY_KEY, "left")
        out = out.withColumn("c_h_adj", _clip01(F.col("c_h_lin") + F.coalesce("residual", F.lit(0.0)))).drop("residual")
    return out.drop("_a", "_b", "_ga", "_gb")

def fuse(way_src: DataFrame, calib: DataFrame, resid: DataFrame, dim_way: DataFrame,
         mode: str = RULES["fusion_mode"]) -> DataFrame:
    p = apply_here_calibration(
        _pivot_sources(way_src).join(dim_way.select("osm_way_id", "highway"), "osm_way_id", "left"), calib, resid)
    has_t, has_h = F.col("c_t").isNotNull(), F.col("c_h").isNotNull()
    qt, qh = F.coalesce("q_t", F.lit(0.0)), F.coalesce("q_h", F.lit(0.0))

    def combine(vt, vh):
        both = vt.isNotNull() & vh.isNotNull()
        weighted = F.when(both & ((qt + qh) > 0), (vt * qt + vh * qh) / (qt + qh)).when(both, vt)
        mixed = weighted if mode == "weighted" else vt
        return F.when(both, mixed).otherwise(F.coalesce(vt, vh))

    return (p.select(
                *CELL,
                F.round(combine(F.col("c_t"), F.col("c_h_adj")), 4).alias("congestion_fused"),
                F.round(combine(F.col("s_t"), F.col("s_h")), 2).alias("speed_fused_kmh"),
                F.round(combine(F.col("ff_t"), F.col("ff_h")), 2).alias("free_flow_kmh"),
                (has_t.cast("int") + has_h.cast("int")).alias("n_sources"),
                F.when(has_t & has_h, "TH").when(has_t, "T").when(has_h, "H").alias("sources"),
                F.round(F.when(has_t, qt).otherwise(qh), 3).alias("confidence_fused"),
                F.round("c_t", 4).alias("congestion_tomtom"),
                F.coalesce("t_derived", F.lit(False)).alias("tomtom_derived"),
                F.round("c_h", 4).alias("congestion_here"),
                F.round("c_h_adj", 4).alias("congestion_here_adj"),
                F.round("q_h", 3).alias("here_quality"))
              .filter(F.col("n_sources") > 0)
              .withColumn("is_imputed", F.lit(False)))

def impute(fused: DataFrame) -> DataFrame:
    """Lưới = (tuyến × chiều có dữ liệu trong ngày) × (các mốc crawl có trong ngày). Ô thiếu được nội suy tuyến
    tính khi có điểm dữ liệu trước và sau cách ô đó <= impute_max_gap_min phút; ngược lại để trống."""
    gap = RULES["impute_max_gap_min"] * 60
    slots = fused.select("date", "ts_5min").distinct()
    ways = fused.select("date", *WAY_KEY).distinct()
    g = ways.join(slots, "date").join(fused, CELL, "left")
    t = F.unix_timestamp("ts_5min")
    w_prev = Window.partitionBy("date", *WAY_KEY).orderBy("ts_5min").rowsBetween(Window.unboundedPreceding, -1)
    w_next = Window.partitionBy("date", *WAY_KEY).orderBy("ts_5min").rowsBetween(1, Window.unboundedFollowing)
    obs = F.col("congestion_fused").isNotNull()
    g = (g.withColumn("_t", t)
          .withColumn("_pt", F.last(F.when(obs, F.col("_t")), ignorenulls=True).over(w_prev))
          .withColumn("_pc", F.last(F.when(obs, F.col("congestion_fused")), ignorenulls=True).over(w_prev))
          .withColumn("_ps", F.last(F.when(obs, F.col("speed_fused_kmh")), ignorenulls=True).over(w_prev))
          .withColumn("_nt", F.first(F.when(obs, F.col("_t")), ignorenulls=True).over(w_next))
          .withColumn("_nc", F.first(F.when(obs, F.col("congestion_fused")), ignorenulls=True).over(w_next))
          .withColumn("_ns", F.first(F.when(obs, F.col("speed_fused_kmh")), ignorenulls=True).over(w_next)))
    g = (g.withColumn("_can", ~obs & F.col("_pt").isNotNull() & F.col("_nt").isNotNull()
                      & ((F.col("_t") - F.col("_pt")) <= gap) & ((F.col("_nt") - F.col("_t")) <= gap))
          .withColumn("_frac", (F.col("_t") - F.col("_pt")) / (F.col("_nt") - F.col("_pt"))))
    can, frac = F.col("_can"), F.col("_frac")
    g = (g.withColumn("congestion_fused", F.when(can, F.round(F.col("_pc") + (F.col("_nc") - F.col("_pc")) * frac, 4))
                      .otherwise(F.col("congestion_fused")))
          .withColumn("speed_fused_kmh", F.when(can, F.round(F.col("_ps") + (F.col("_ns") - F.col("_ps")) * frac, 2))
                      .otherwise(F.col("speed_fused_kmh")))
          .withColumn("is_imputed", can)
          .withColumn("n_sources", F.coalesce("n_sources", F.lit(0)))
          .withColumn("tomtom_derived", F.coalesce("tomtom_derived", F.lit(False)))
          .filter(F.col("congestion_fused").isNotNull())
          .drop("_t", "_pt", "_pc", "_ps", "_nt", "_nc", "_ns", "_can", "_frac"))
    return g.withColumn("level", level_col(F.col("congestion_fused")))

def _is_peak(ts_col):
    m = F.hour(ts_col) * 60 + F.minute(ts_col)
    cond = F.lit(False)
    for a, b in PEAK_WINDOWS_MIN:
        cond = cond | ((m >= a) & (m < b))
    return cond

def to_15min(fused: DataFrame) -> DataFrame:
    ts15 = F.timestamp_seconds(F.floor(F.unix_timestamp("ts_5min") / 900) * 900)
    out = (fused.withColumn("ts_15min", ts15)
                .groupBy("date", "ts_15min", *WAY_KEY)
                .agg(F.round(F.avg("congestion_fused"), 4).alias("congestion"),
                     F.round(F.avg("speed_fused_kmh"), 2).alias("speed_kmh"),
                     F.round(F.avg("congestion_tomtom"), 4).alias("congestion_tomtom"),
                     F.round(F.avg("congestion_here_adj"), 4).alias("congestion_here_adj"),
                     F.round(F.avg("here_quality"), 3).alias("here_quality"),
                     F.count("*").alias("n_obs_5min"),
                     F.max("n_sources").alias("n_sources"),
                     F.round(F.avg((F.col("n_sources") == 2).cast("double")), 3).alias("share_both_sources"),
                     F.round(F.avg(F.col("tomtom_derived").cast("double")), 3).alias("share_tomtom_derived"),
                     F.round(F.avg(F.col("is_imputed").cast("double")), 3).alias("imputed_share")))
    return out.withColumn("level", level_col(F.col("congestion"))).withColumn("is_peak", _is_peak(F.col("ts_15min")))

def build_features(f15: DataFrame, dim_way: DataFrame, target_dates: list[str], rules: dict = RULES) -> DataFrame:
    base = f15.filter(F.col("date").isin(target_dates))
    hist = f15.select(*WAY_KEY, F.col("ts_15min").alias("_ts"), F.col("congestion").alias("_c"))

    def shift(df, seconds, name):
        h = hist.select(*WAY_KEY, F.timestamp_seconds(F.unix_timestamp("_ts") + seconds).alias("ts_15min"),
                        F.col("_c").alias(name))
        return df.join(h, [*WAY_KEY, "ts_15min"], "left")

    out = base
    for k in (1, 2, 3, 4):
        out = shift(out, 900 * k, f"lag_{k}")
    out = shift(out, 86400, "same_time_yesterday")
    out = shift(out, 7 * 86400, "same_time_last_week")
    for hmin in rules["target_horizons_min"]:
        out = shift(out, -60 * hmin, f"target_{hmin}min")
    lags = [F.col(f"lag_{k}") for k in (1, 2, 3, 4)]
    n_lag = sum(F.when(c.isNotNull(), 1).otherwise(0) for c in lags)
    s_lag = sum(F.coalesce(c, F.lit(0.0)) for c in lags)
    way = dim_way.select("osm_way_id", F.col("name").alias("road_name"), "highway")
    return (out.withColumn("rolling_mean_1h", F.when(n_lag > 0, F.round(s_lag / n_lag, 4)))
               .withColumn("hour", F.hour("ts_15min"))
               .withColumn("minute_of_day", F.hour("ts_15min") * 60 + F.minute("ts_15min"))
               .withColumn("dow", F.dayofweek("ts_15min"))            # 1 = Chủ nhật ... 7 = Thứ bảy
               .withColumn("is_weekend", F.dayofweek("ts_15min").isin(1, 7))
               .join(way, "osm_way_id", "left"))