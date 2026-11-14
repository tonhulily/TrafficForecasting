"""Báo cáo chất lượng dữ liệu theo ngày.

Ghi lake/gold/quality_daily/date=YYYY-MM-DD.json và tổng hợp mọi ngày ra reports/quality/
(quality_report.md để đọc, quality_daily.csv để vẽ biểu đồ).

Nội dung mỗi ngày:
  1. Lượt crawl  : theo manifest – số lượt thành công/lỗi mỗi tiến trình, so với lịch mặc định trong khoảng thời gian có dữ liệu
  2. Tiền xử lý  : dòng đọc được, dòng trùng đã loại (từ _stats), dòng không hợp lệ theo lý do, đường đóng, HERE không real-time
  3. Ghép OSM    : tỉ lệ đoạn (theo số đoạn và theo chiều dài) ghép được vào tuyến OSM
  4. Độ phủ      : trên lưới tuyến × chiều × mốc crawl của ngày – có TomTom, có HERE, sau hợp nhất, sau nội suy
"""
import csv
import json
from datetime import datetime
from pathlib import Path

from pyspark.sql import SparkSession
from pyspark.sql import functions as F

from processing.common.schedule import expected_slots
from processing.config import BRONZE_ROOTS, LAKE

REPORT_DIR = Path("reports/quality")

def manifest_summary(lake: Path, d: str) -> dict:
    runs = {}
    for root in BRONZE_ROOTS:
        for f in (lake / root / "manifest").glob(f"source=*/date={d}.jsonl"):
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                runs[(r.get("process"), r.get("run_id") or r.get("ts_slot"))] = r
    out = {}
    for proc in sorted({k[0] for k in runs}):
        rs = [r for (p, _), r in runs.items() if p == proc]
        slots = sorted(datetime.fromisoformat(r["ts_slot"]) for r in rs if r.get("ts_slot"))
        exp = expected_slots(slots[0], slots[-1]) if slots else 0
        ok = sum(1 for r in rs if r.get("ok"))
        out[proc] = {"runs": len(rs), "ok": ok, "failed": len(rs) - ok,
                     "first_slot": slots[0].strftime("%H:%M") if slots else None,
                     "last_slot": slots[-1].strftime("%H:%M") if slots else None,
                     "expected_by_default_schedule": exp,
                     "rows": sum(r.get("n_rows") or 0 for r in rs)}
    return out

def run(spark: SparkSession, dates: list[str], lake: Path = LAKE):
    silver = spark.read.parquet(str(lake / "silver" / "segment_obs")).filter(F.col("date").isin(dates))
    flags = {(r["date"], r["source"]): r.asDict() for r in silver.groupBy("date", "source").agg(
        F.count("*").alias("rows"),
        F.sum((~F.col("is_valid")).cast("int")).alias("invalid"),
        F.sum(F.col("is_closed").cast("int")).alias("closed"),
        F.sum((~F.col("is_realtime")).cast("int")).alias("not_realtime"),
        F.sum((F.col("has_rel") == False).cast("int")).alias("tomtom_speed_only"),   # noqa: E712
        F.sum(F.col("osm_way_id").isNull().cast("int")).alias("no_osm")).collect()}
    reasons = {}
    for r in (silver.filter(F.col("invalid_reason").isNotNull())
              .select("date", "source", F.explode(F.split("invalid_reason", ",")).alias("reason"))
              .groupBy("date", "source", "reason").count().collect()):
        reasons.setdefault((r["date"], r["source"]), {})[r["reason"]] = r["count"]

    # ghép OSM theo số đoạn và theo chiều dài (các đoạn xuất hiện trong ngày)
    match = spark.read.parquet(str(lake / "silver" / "segment_osm_match" / "data.parquet")) \
        .select("source", "seg_key", "seg_matched").distinct()
    segs = silver.select("date", "source", "seg_key", "length_m").distinct().join(match, ["source", "seg_key"], "left")
    osm = {(r["date"], r["source"]): r.asDict() for r in segs.groupBy("date", "source").agg(
        F.count("*").alias("segments"),
        F.round(F.avg(F.coalesce(F.col("seg_matched"), F.lit(False)).cast("double")), 4).alias("matched_by_count"),
        F.round(F.sum(F.when(F.col("seg_matched"), F.col("length_m")).otherwise(0)) / F.sum("length_m"), 4)
        .alias("matched_by_length")).collect()}

    # độ phủ trên lưới tuyến × chiều × mốc của ngày
    f5 = spark.read.parquet(str(lake / "gold" / "way_fused_5min")).filter(F.col("date").isin(dates))
    cov = {r["date"]: r.asDict() for r in f5.groupBy("date").agg(
        F.countDistinct("osm_way_id", "direction").alias("ways"),
        F.countDistinct("ts_5min").alias("slots"),
        F.sum(F.col("congestion_tomtom").isNotNull().cast("int")).alias("cells_tomtom"),
        F.sum(F.col("tomtom_derived").cast("int")).alias("cells_tomtom_derived"),
        F.sum(F.col("congestion_here").isNotNull().cast("int")).alias("cells_here"),
        F.sum(((F.col("n_sources") == 2)).cast("int")).alias("cells_both"),
        F.sum((F.col("n_sources") > 0).cast("int")).alias("cells_fused"),
        F.sum(F.col("is_imputed").cast("int")).alias("cells_imputed")).collect()}

    out_dir = lake / "gold" / "quality_daily"
    out_dir.mkdir(parents=True, exist_ok=True)
    stats_dir = lake / "_stats" / "silver"
    for d in dates:
        c = cov.get(d, {})
        universe = (c.get("ways") or 0) * (c.get("slots") or 0)
        pct = lambda n: round(n / universe, 4) if universe else None
        st = stats_dir / f"date={d}.json"
        rep = {
            "date": d,
            "crawl_runs": manifest_summary(lake, d),
            "preprocess": {
                "layers": json.loads(st.read_text(encoding="utf-8"))["layers"] if st.exists() else {},
                "by_source": {s: {**{k: v for k, v in flags.get((d, s), {}).items() if k not in ("date", "source")},
                                  "invalid_reasons": reasons.get((d, s), {})}
                              for s in ("tomtom", "here")},
            },
            "osm_match": {s: {k: v for k, v in osm.get((d, s), {}).items() if k not in ("date", "source")}
                          for s in ("tomtom", "here")},
            "coverage": {"ways_x_direction": c.get("ways"), "crawl_slots": c.get("slots"), "grid_cells": universe,
                         "tomtom_only_source": pct(c.get("cells_tomtom") or 0),
                         "tomtom_derived_from_speed": pct(c.get("cells_tomtom_derived") or 0),
                         "here_only_source": pct(c.get("cells_here") or 0),
                         "both_sources": pct(c.get("cells_both") or 0),
                         "after_fusion": pct(c.get("cells_fused") or 0),
                         "after_imputation": pct((c.get("cells_fused") or 0) + (c.get("cells_imputed") or 0))},
        }
        (out_dir / f"date={d}.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    write_report(lake)

def write_report(lake: Path = LAKE):
    """Tổng hợp mọi ngày ra reports/quality/quality_report.md và quality_daily.csv."""
    reps = [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted((lake / "gold" / "quality_daily").glob("date=*.json"))]
    if not reps:
        return
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for r in reps:
        cr, pp, om, cv = r["crawl_runs"], r["preprocess"], r["osm_match"], r["coverage"]
        dup = sum(v.get("duplicates_removed", 0) for v in pp["layers"].values())
        row = {"date": r["date"]}
        for proc in ("tomtom_rel", "tomtom_abs", "here"):
            x = cr.get(proc, {})
            row[f"{proc}_ok"] = x.get("ok")
            row[f"{proc}_failed"] = x.get("failed")
            row[f"{proc}_expected"] = x.get("expected_by_default_schedule")
        for s in ("tomtom", "here"):
            b = pp["by_source"].get(s, {})
            row[f"{s}_rows"] = b.get("rows")
            row[f"{s}_invalid_pct"] = round(b["invalid"] / b["rows"], 4) if b.get("rows") else None
            row[f"{s}_osm_matched_len"] = om.get(s, {}).get("matched_by_length")
        row["here_not_realtime_pct"] = (round(pp["by_source"]["here"]["not_realtime"] / pp["by_source"]["here"]["rows"], 4)
                                        if pp["by_source"].get("here", {}).get("rows") else None)
        tt = pp["by_source"].get("tomtom", {})
        row["tomtom_speed_only_pct"] = round(tt["tomtom_speed_only"] / tt["rows"], 4) if tt.get("rows") else None
        row["duplicates_removed"] = dup
        row.update({f"cov_{k}": v for k, v in cv.items() if k not in ("grid_cells",)})
        rows.append(row)
    with open(REPORT_DIR / "quality_daily.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    fmt = lambda v: "–" if v is None else (f"{v:.1%}" if isinstance(v, float) else f"{v:,}")
    lines = ["# Báo cáo chất lượng dữ liệu (tự sinh bởi processing/batch/data_quality.py)", "",
             "## 1. Lượt crawl thành công / theo lịch mặc định", "",
             "| Ngày | TomTom rel | TomTom abs | HERE | Lỗi |", "|---|---|---|---|---|"]
    for r in rows:
        fail = sum((r.get(f"{p}_failed") or 0) for p in ("tomtom_rel", "tomtom_abs", "here"))
        cell = lambda p: f"{fmt(r.get(f'{p}_ok'))} / {fmt(r.get(f'{p}_expected'))}"
        lines.append(f"| {r['date']} | {cell('tomtom_rel')} | {cell('tomtom_abs')} | {cell('here')} | {fail} |")
    lines += ["", "## 2. Tiền xử lý và ghép OSM", "",
              "| Ngày | Dòng TomTom | TomTom chỉ có tốc độ | Không hợp lệ TomTom | Dòng HERE | Không hợp lệ HERE | HERE không real-time | Trùng đã loại | Ghép OSM TomTom (chiều dài) | Ghép OSM HERE (chiều dài) |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['date']} | {fmt(r['tomtom_rows'])} | {fmt(r['tomtom_speed_only_pct'])} | {fmt(r['tomtom_invalid_pct'])} | "
                     f"{fmt(r['here_rows'])} | {fmt(r['here_invalid_pct'])} | {fmt(r['here_not_realtime_pct'])} | "
                     f"{fmt(r['duplicates_removed'])} | {fmt(r['tomtom_osm_matched_len'])} | {fmt(r['here_osm_matched_len'])} |")
    lines += ["", "## 3. Độ phủ trên lưới tuyến × chiều × mốc crawl", "",
              "| Ngày | Tuyến × chiều | Mốc | Có TomTom | trong đó suy từ tốc độ | Có HERE | Cả 2 | Sau hợp nhất | Sau nội suy |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['date']} | {fmt(r['cov_ways_x_direction'])} | {fmt(r['cov_crawl_slots'])} | "
                     f"{fmt(r['cov_tomtom_only_source'])} | {fmt(r.get('cov_tomtom_derived_from_speed'))} | "
                     f"{fmt(r['cov_here_only_source'])} | {fmt(r['cov_both_sources'])} | "
                     f"{fmt(r['cov_after_fusion'])} | {fmt(r['cov_after_imputation'])} |")
    lines += ["", "Ghi chú: \"Có TomTom\" / \"Có HERE\" = tỉ lệ ô có dữ liệu của nguồn đó (trước hợp nhất). "
              "\"TomTom chỉ có tốc độ\": đoạn layer absolute không khớp đoạn layer relative (TomTom cắt đường theo "
              "mức giao thông); congestion của tuyến được suy từ tốc độ và free-flow tham chiếu. "
              "Ngày đầu và cuối của mỗi đợt crawl chỉ có một phần ngày nên số lượt thấp hơn."]
    (REPORT_DIR / "quality_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Bao cao chat luong: {REPORT_DIR / 'quality_report.md'}")