"""Chạy toàn bộ xử lý batch, tự phát hiện ngày cần xử lý.

  1. Quét file parsed ở mọi nguồn bronze (manual + server), so dấu vân tay từng ngày với lần chạy trước
     -> chỉ xử lý ngày mới hoặc ngày có file thay đổi (ví dụ hôm nay vừa đồng bộ thêm từ bucket).
  2. Cập nhật dim_segment (hình học)            -> silver/dim_segment
  3. Ghép đoạn mới vào tuyến OSM                 -> silver/dim_osm_way, silver/segment_osm_match
     (vùng OSM hoặc quy tắc ghép osm_* đổi -> ghép lại toàn bộ đoạn và xử lý lại mọi ngày)
  4. Tiền xử lý 10 bước                          -> silver/segment_obs
  5. Hợp nhất 2 nguồn, 15 phút, feature          -> gold/*
  6. Báo cáo chất lượng                          -> gold/quality_daily, reports/quality/
  7. Lưu dấu vân tay                             -> _state/bronze_fingerprints.json

Ví dụ (trong Docker, xem run_daily.ps1 / run_daily.sh):
  python -m processing.run_daily                  # chỉ ngày mới / thay đổi
  python -m processing.run_daily --full           # xử lý lại toàn bộ
  python -m processing.run_daily --dates 2026-11-09 2026-11-10
"""
import argparse
import json
import time

import subprocess
import sys

from processing.batch import bronze_to_silver, data_quality, osm_match, silver_to_gold
from processing.common.spark import get_spark
from processing.config import LAKE

STEPS = ["dims", "osm", "silver", "gold", "quality"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--full", action="store_true", help="xử lý lại mọi ngày")
    ap.add_argument("--dates", nargs="*", help="chỉ xử lý các ngày này (YYYY-MM-DD)")
    ap.add_argument("--from-step", choices=STEPS, default=STEPS[0],
                    help="chạy tiếp từ bước này (khi các bước trước đã xong ở lần chạy lỗi)")
    args = ap.parse_args()
    run_step = lambda s: STEPS.index(s) >= STEPS.index(args.from_step)
    t0 = time.time()

    state_path = LAKE / "_state" / "bronze_fingerprints.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    files_by_date = bronze_to_silver.list_parsed(LAKE)
    prints = {d: bronze_to_silver.fingerprint(fs, LAKE) for d, fs in files_by_date.items()}
    if args.dates:
        dates = sorted(d for d in args.dates if d in files_by_date)
    elif args.full:
        dates = sorted(files_by_date)
    else:
        dates = sorted(d for d, fp in prints.items() if state.get(d) != fp)
        if run_step("osm") and osm_match.needs_rematch(LAKE):
            # vùng OSM / quy tắc ghép đổi -> tuyến gắn với mọi đoạn đổi -> làm lại mọi ngày, kể cả khi không có dữ liệu mới
            print("Vung OSM hoac quy tac ghep OSM thay doi -> xu ly lai tat ca cac ngay")
            dates = sorted(files_by_date)
    print(f"Bronze: {len(files_by_date)} ngay, {sum(map(len, files_by_date.values())):,} file parsed")
    if not dates:
        print("Khong co du lieu moi. Ket thuc.")
        return
    print("Ngay can xu ly:", ", ".join(dates))

    spark = get_spark()
    spark.sparkContext.setLogLevel("WARN")
    parsed = None
    if run_step("dims") or run_step("silver"):
        parsed = bronze_to_silver.read_dates(spark, files_by_date, dates)

    if run_step("dims"):
        print("\n[1/5] Cap nhat dim_segment")
        bronze_to_silver.build_dim_segment(spark, parsed, LAKE)
    if run_step("osm"):
        print("\n[2/5] Ghep doan duong vao tuyen OSM")
        res = osm_match.run(LAKE)
        all_dates = sorted(files_by_date)
        if res.get("rematched") and dates != all_dates:
            # mạng đường OSM đổi -> tuyến gắn với mọi đoạn đổi -> phải làm lại silver/gold của MỌI ngày
            print("OSM duoc ghep lai toan bo -> xu ly lai silver/gold cho tat ca", len(all_dates), "ngay")
            dates = all_dates
            if parsed is not None:
                parsed.unpersist()
            parsed = bronze_to_silver.read_dates(spark, files_by_date, dates) if run_step("silver") else None
    if run_step("silver"):
        print("\n[3/5] Tien xu ly Bronze -> Silver")
        bronze_to_silver.run(spark, parsed, dates, LAKE)
    if parsed is not None:
        parsed.unpersist()
    if run_step("gold"):
        print("\n[4/5] Hop nhat 2 nguon Silver -> Gold")
        silver_to_gold.run(spark, dates, LAKE)
    print("\n[5/5] Bao cao chat luong")
    data_quality.run(spark, dates, LAKE)

    spark.stop()

    print("\n[Kiem tra] Tinh dung cua Silver/Gold")
    ok = subprocess.run([sys.executable, "-m", "processing.analysis.validate_outputs"]).returncode == 0
    if not ok:
        # không lưu dấu vân tay -> lần chạy sau sẽ xử lý lại các ngày này
        sys.exit("CO KIEM TRA FAIL: khong luu trang thai, xem log ben tren.")
    state.update({d: prints[d] for d in dates})
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=1))
    print(f"\nXong {len(dates)} ngay trong {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
