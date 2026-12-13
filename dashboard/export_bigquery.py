#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Cầu nối BigQuery -> CSV cho dashboard TV4.

Chạy định kỳ (cron) để đè các file CSV trong dashboard/data/ — kết hợp với
cơ chế dashboard tự đọc lại file mỗi 5 phút (trang 6), bản đồ "Hiện tại"
sẽ tươi theo nhịp dữ liệu của traffic_live trên BigQuery.

Chuẩn bị (một lần):
    1. Cài Google Cloud CLI: https://cloud.google.com/sdk/docs/install
    2. Đăng nhập (mở trình duyệt, dùng tài khoản được nhóm cấp quyền):
           gcloud auth application-default login
    3. Cài thư viện (đã có sẵn trong .venv của dự án):
           .venv/bin/pip install google-cloud-bigquery

Cách chạy thủ công:
    .venv/bin/python dashboard/export_bigquery.py --live    # chỉ trang Hiện tại
    .venv/bin/python dashboard/export_bigquery.py --static  # 5 trang tĩnh
    .venv/bin/python dashboard/export_bigquery.py --all     # cả 6

Cron gợi ý (crontab -e) — live mỗi 5 phút, tĩnh 06:30 mỗi ngày:
    */5 * * * * cd /home/<user>/Project/TrafficForecasting && .venv/bin/python dashboard/export_bigquery.py --live >> dashboard/export.log 2>&1
    30 6 * * *  cd /home/<user>/Project/TrafficForecasting && .venv/bin/python dashboard/export_bigquery.py --static >> dashboard/export.log 2>&1

Nguyên tắc an toàn:
    - Ghi file tạm rồi mới thay thế (dashboard không bao giờ đọc giữa chừng)
    - Truy vấn lỗi hoặc trả 0 dòng -> GIỮ file cũ, không đè
    - Chỉ đọc BigQuery, không ghi gì vào đó
"""
import argparse
import csv
import datetime
import os
import pathlib
import sys
import tempfile

try:
    from google.cloud import bigquery
except ImportError:
    sys.exit("Chưa cài google-cloud-bigquery — chạy: .venv/bin/pip install google-cloud-bigquery")

PROJECT = "project-1e7fe284-72ce-467c-baf"
LOCATION = "us-central1"
ROOT = pathlib.Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
SQL_DIR = ROOT / "sql"

# tên file CSV xuất ra -> file SQL nguồn
LIVE_JOB = {"live": "06_live.sql"}
STATIC_JOBS = {
    "daily": "01_daily.sql",
    "heatmap": "02_heatmap.sql",
    "top_duong": "03_top_duong.sql",
    "ban_do_cao_diem": "04_ban_do_cao_diem.sql",
    "so_sanh_nguon": "05_so_sanh_nguon.sql",
    "ti_le_4_muc": "07_ti_le_4_muc.sql",
}

def log(msg: str) -> None:
    print(f"[{datetime.datetime.now().strftime('%d/%m %H:%M:%S')}] {msg}", flush=True)

def export_one(client: bigquery.Client, out_name: str, sql_file: str) -> None:
    sql = (SQL_DIR / sql_file).read_text(encoding="utf-8")
    out_path = DATA_DIR / f"{out_name}.csv"
    try:
        result = client.query(sql).result()
        schema = [f.name for f in result.schema]
        rows = [tuple(r.values()) for r in result]
    except Exception as e:  # lỗi mạng/quota/SQL -> giữ file cũ
        log(f"LỖI   {out_name}.csv: {e}")
        return
    if not rows:
        log(f"TRỐNG {out_name}.csv: 0 dòng -> giữ file cũ")
        return
    fd, tmp = tempfile.mkstemp(dir=DATA_DIR, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f, lineterminator="\n")
            w.writerow(schema)
            for row in rows:
                w.writerow([
                    "" if v is None else
                    str(v).lower() if isinstance(v, bool) else str(v)
                    for v in row
                ])
        os.replace(tmp, out_path)
        log(f"OK    {out_name}.csv: {len(rows)} dòng")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def main() -> None:
    ap = argparse.ArgumentParser(description="Xuất dữ liệu BigQuery -> CSV cho dashboard")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--live", action="store_true", help="chỉ trang Hiện tại (live.csv)")
    g.add_argument("--static", action="store_true", help="5 trang tĩnh (daily, heatmap, ...)")
    g.add_argument("--all", action="store_true", help="cả 6 file")
    args = ap.parse_args()
    jobs = {}
    if args.all or args.static or not (args.live or args.static or args.all):
        jobs.update(STATIC_JOBS if (args.all or args.static or not args.live) else {})
    if args.all or args.live or not (args.static or args.all):
        jobs.update(LIVE_JOB)
    if not jobs:
        sys.exit("Không có việc nào được chọn: dùng --live / --static / --all")
    try:
        client = bigquery.Client(project=PROJECT, location=LOCATION)
    except Exception as e:
        sys.exit(
            f"Không tạo được BigQuery client: {e}\n"
            "Đăng nhập trước: gcloud auth application-default login"
        )
    log(f"Bắt đầu xuất: {', '.join(jobs)}")
    for out_name, sql_file in jobs.items():
        export_one(client, out_name, sql_file)
    log("Xong.")

if __name__ == "__main__":
    main()
