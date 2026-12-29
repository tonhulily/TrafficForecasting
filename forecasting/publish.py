"""Cập nhật có điều kiện cho kỳ 23–28/12. Kiểm tra lại trước khi cho TV4 xuất CSV."""

import uuid
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from .config import (
    DAYS,
    DB,
    EC,
    ET,
    EVAL,
    EXPECTED,
    NEW,
    OLD,
    PC,
    PRED,
    PT,
    REGION,
    RELEASE,
    RELEASE_CREATED,
    RESULT,
    parser,
    session,
)
from .config import require as check
from .storage import checksum as sha
from .storage import login
from .validation import OLD_STAMP, prepare, utc, verify_eval

RANGE = "`date` BETWEEN DATE '2026-12-23' AND DATE '2026-12-28'"
PERIOD = "eval_start=DATE '2026-12-23' AND eval_end=DATE '2026-12-28'"
E_FIELDS = ", ".join("`" + k + "`" for k in EC)
OLD_FILTER = "model_version='" + OLD + "' AND created_at=TIMESTAMP '2026-12-29 03:43:10.368000+00'"
CONFIRM = "GHI FINAL22"


def query(client, sql, cap=1_800_000_000, log=False):
    from google.cloud import bigquery as bq

    cfg = bq.QueryJobConfig(use_query_cache=False, maximum_bytes_billed=cap)
    job = client.query(sql, job_config=cfg, location=REGION)
    if log:
        print("Job BigQuery", job.job_id, flush=True)
    rows = [dict(r.items()) for r in job.result()]
    print("Dữ liệu xử lý", round((job.total_bytes_processed or 0) / 1e6, 2), "MB")
    return rows


def schemas(client):
    check(client.get_dataset(DB).location.lower() == REGION, "Sai vùng của dataset.")
    alias = {"INTEGER": "INT64", "FLOAT": "FLOAT64"}
    result = []
    for dest, cols, types in [(PRED, PC, PT), (EVAL, EC, ET)]:
        tb = client.get_table(dest)
        check(
            tb.table_type == "TABLE"
            and [(c.name, alias.get(c.field_type, c.field_type)) for c in tb.schema]
            == list(zip(cols, types)),
            "Schema khác hợp đồng TV4 tại " + dest,
        )
        if dest == PRED:
            check(
                tb.time_partitioning
                and tb.time_partitioning.field == "date"
                and tb.time_partitioning.type_ == "DAY"
                and tb.clustering_fields == ["osm_way_id", "horizon_min"],
                "Phân vùng hoặc cụm sai thiết kế.",
            )
        result.append(tb.schema)
    return result


def summary_sql(table):
    return f"""WITH per_key AS (
      SELECT `date` AS d, horizon_min AS h, forecast_ts, osm_way_id, direction,
          COUNT(*) AS copies, ANY_VALUE(model_version) AS v, ANY_VALUE(created_at) AS t,
          ANY_VALUE(congestion_pred) AS val
      FROM `{table}` WHERE {RANGE}
      GROUP BY 1,2,3,4,5)
    SELECT d,h,v,t,SUM(copies) AS n,SUM(copies-1) AS dup,SUM(val) AS sum_pred
    FROM per_key GROUP BY 1,2,3,4 ORDER BY 1,2"""


def classify(rows, ev, plan):
    check(
        len(rows) == 18
        and {(r["d"], r["h"]): r["n"] for r in rows} == EXPECTED
        and not any(r["dup"] for r in rows),
        "Dừng. BigQuery thiếu ngày, khác số dòng, có khóa trùng hoặc lẫn phiên bản.",
    )
    versions = {(r["v"], utc(r["t"])) for r in rows}
    if versions == {(NEW, plan["stamp"])}:
        check(
            all(
                np.isclose(r["sum_pred"], plan["sums"][r["d"], r["h"]], rtol=1e-9, atol=1e-6)
                for r in rows
            ),
            "Đã có mã Final_22 nhưng tổng chỉ số khác tệp. Không ghi thêm.",
        )
        verify_eval(pd.DataFrame(ev, columns=EC), plan["stamp"])
        return "already"
    check(
        versions == {(OLD, OLD_STAMP)},
        "Dừng. Phiên bản hoặc giờ tạo không khớp bản cũ đã kiểm chứng.",
    )
    check(not ev, "Dừng. Đã có dòng đánh giá kỳ 23–28/12 cần đối chiếu trước khi ghi.")
    return "ready"


def inspect(client, plan):
    rows = query(client, summary_sql(PRED))
    ev = query(client, f"SELECT {E_FIELDS} FROM `{EVAL}` WHERE {PERIOD} LIMIT 100")
    print(
        "BigQuery hiện có",
        len(rows),
        "nhóm ·",
        f"{sum(x['n'] for x in rows):,}",
        "dự báo ·",
        len(ev),
        "dòng đánh giá kỳ 23–28/12",
    )
    print("Phiên bản và giờ tạo", sorted({(str(x["v"]), str(x["t"])) for x in rows})[:5])
    state = classify(rows, ev, plan)
    if state == "already":
        print(
            "ĐÃ KHỚP FINAL_22 · đủ 18 nhóm, không trùng khóa, khớp tổng chỉ số từng nhóm và 36 dòng điểm. Không cần nạp lại."
        )
    else:
        print("SẴN SÀNG · BigQuery đang là Final_08, đúng 18 nhóm và chưa có điểm kỳ này.")
    return state


def stage(client, schema, path, n):
    from google.cloud import bigquery as bq

    ident = DB + "._tv1_stage_" + uuid.uuid4().hex
    tb = bq.Table(ident, schema=schema)
    tb.expires = datetime.now(timezone.utc) + timedelta(hours=12)
    client.create_table(tb)
    cfg = bq.LoadJobConfig(
        schema=schema,
        source_format=bq.SourceFormat.PARQUET,
        write_disposition=bq.WriteDisposition.WRITE_EMPTY,
    )
    with path.open("rb") as f:
        job = client.load_table_from_file(f, ident, job_config=cfg, location=REGION)
        job.result()
    check(client.get_table(ident).num_rows == n, "Bảng tạm thiếu dòng. Chưa cập nhật bảng đích.")
    return ident


def archive_sql(backup):
    return f"""CREATE TABLE `{backup}`
      OPTIONS (expiration_timestamp=TIMESTAMP_ADD(CURRENT_TIMESTAMP(), INTERVAL 7 DAY))
      AS SELECT * FROM `{PRED}` WHERE {RANGE} AND {OLD_FILTER}"""


def change_sql(sp, se, plan):
    n = sum(EXPECTED.values())
    stamp = plan["stamp"].strftime("%Y-%m-%d %H:%M:%S.%f+00")
    return f"""BEGIN TRANSACTION;
    SELECT IF(COUNT(*)={n} AND COUNTIF({OLD_FILTER})={n}, TRUE, ERROR('Old batch changed')) AS ok_old
      FROM `{PRED}` WHERE {RANGE};
    SELECT IF(COUNT(*)=0, TRUE, ERROR('Evaluation already exists')) AS ok_empty
      FROM `{EVAL}` WHERE {PERIOD};
    UPDATE `{PRED}` AS p
      SET congestion_pred=s.congestion_pred, model_version=s.model_version, created_at=s.created_at
      FROM `{sp}` AS s
      WHERE p.{RANGE} AND p.model_version='{OLD}'
        AND p.created_at=TIMESTAMP '2026-12-29 03:43:10.368000+00'
        AND p.`date`=s.`date` AND p.horizon_min=s.horizon_min
        AND p.forecast_ts=s.forecast_ts AND p.target_ts=s.target_ts
        AND p.osm_way_id=s.osm_way_id AND p.direction=s.direction;
    INSERT INTO `{EVAL}` ({E_FIELDS}) SELECT {E_FIELDS} FROM `{se}`;
    SELECT IF(COUNT(*)={n} AND COUNTIF(model_version='{NEW}' AND created_at=TIMESTAMP '{stamp}'
       AND congestion_pred BETWEEN 0 AND 1)={n},TRUE,ERROR('Prediction keys or rows do not match')) AS ok_new
       FROM `{PRED}` WHERE {RANGE};
    SELECT IF(COUNT(*)=36 AND COUNTIF(created_at=TIMESTAMP '{stamp}')=36,TRUE,ERROR('Evaluation batch mismatch')) AS ok_eval
       FROM `{EVAL}` WHERE {PERIOD};
    COMMIT TRANSACTION;"""


def publish(client, plan, consent):
    if consent != CONFIRM:
        print("Đã bỏ qua bước ghi. Hai bảng giữ nguyên.")
        return
    sch = schemas(client)
    if inspect(client, plan) == "already":
        return
    check(
        [sha(p) for p in plan["files"]] == plan["digests"],
        "Tệp tạm đã thay đổi. Chạy lại bước xem trước.",
    )
    print("Đang nạp hai bảng tạm, tự hết hạn sau 12 giờ.", flush=True)
    sp = stage(client, sch[0], plan["files"][0], sum(EXPECTED.values()))
    se = stage(client, sch[1], plan["files"][1], 36)
    rows = query(client, summary_sql(sp))
    ev = query(client, f"SELECT {E_FIELDS} FROM `{se}` LIMIT 100")
    check(classify(rows, ev, plan) == "already", "Bảng tạm không khớp. Chưa cập nhật bảng đích.")
    backup = DB + "._tv1_backup_2328_" + uuid.uuid4().hex
    query(client, archive_sql(backup), log=True)
    check(
        client.get_table(backup).num_rows == sum(EXPECTED.values()),
        "Số dòng sao lưu sai. Chưa cập nhật bảng đích.",
    )
    print("Bản sao dự báo cũ, hết hạn sau 7 ngày", backup, flush=True)
    print(
        "Đang cập nhật đúng các khóa 23–28/12 và thêm 36 dòng đánh giá trong một giao dịch.",
        flush=True,
    )
    query(client, change_sql(sp, se, plan), cap=5_000_000_000, log=True)
    print("BigQuery đã hoàn tất giao dịch. Đối chiếu trước khi báo TV4.")


def latest_sql():
    return f"""WITH pred AS (
          SELECT model_version v,MAX(created_at) AS t FROM `{PRED}` GROUP BY 1
        ), latest AS (SELECT MAX(t) AS newest FROM pred)
        SELECT ARRAY(SELECT v FROM pred,latest WHERE t=newest AND v IS NOT NULL) AS versions,
          (SELECT MAX(eval_end) FROM `{EVAL}` WHERE model='final_index') AS last_eval,
          (SELECT COUNT(*) FROM `{EVAL}` WHERE eval_end=DATE '2026-12-28' AND eval_start!=DATE '2026-12-23'
           AND model IN ('final_index','giu_nguyen_hien_tai','trung_binh_lich_su')) AS other_periods"""


def verify(client, plan):
    if inspect(client, plan) != "already":
        print("Final_22 chưa được nạp. Dashboard vẫn dùng dữ liệu trước đó.")
        return
    latest = query(client, latest_sql())[0]
    print(
        "Theo quy tắc TV4, phiên bản mới nhất",
        latest["versions"],
        "· ngày kết thúc kỳ đánh giá",
        latest["last_eval"],
    )
    if (
        latest["versions"] == [NEW]
        and latest["last_eval"] == DAYS[-1]
        and latest["other_periods"] == 0
    ):
        print("ĐẠT · TV4 có thể xuất lại CSV bằng lệnh sau tại thư mục gốc repo")
        print(".venv/bin/python dashboard/export_bigquery.py --dubao")
    else:
        print(
            "Đã nạp nhưng TV4 có thể chọn kỳ khác. Kiểm tra bộ lọc trước khi xuất CSV. Không nạp lại."
        )


def result_folder(work, result=RESULT):
    from pathlib import Path

    check(
        Path(result).name == result and result.startswith("dashboard_"),
        "Cần tên thư mục dashboard_... ngay dưới thư mục Final_22",
    )
    return work / RELEASE / result / "23_28"


def process(run, result=RESULT, *, verify_bq=False, write_bq=False):
    """Xem trước ngoại tuyến. Chỉ nhánh có xác nhận mới được ghi."""
    folder = result_folder(run.work, result)
    plan = prepare(folder, run.cache)
    if not (write_bq or verify_bq):
        print("Chỉ kiểm tra tệp. Chưa kết nối BigQuery.")
        return
    check(
        plan["stamp"] == pd.Timestamp(RELEASE_CREATED) and result == RESULT,
        "Chỉ đối chiếu hoặc công bố thư mục chính thức đã kiểm tra ngày 29/12. Bỏ --result.",
    )
    client = login()
    schemas(client)
    if write_bq:
        status = inspect(client, plan)
        if status == "ready":
            value = input(
                "Nhập GHI FINAL22 để thay dự báo Final_08 hoặc nhấn Enter để bỏ qua. "
            ).strip()
            if value != CONFIRM:
                print("Đã bỏ qua bước ghi.")
                return
            publish(client, plan, value)
    verify(client, plan)


def main(argv=None):
    arg = parser("Kiểm tra bộ đã xuất. Chỉ thay đúng Final_08 nếu được yêu cầu.")
    arg.add_argument("--result", default=RESULT, help="Tên thư mục dashboard_... của Final_22")
    mode = arg.add_mutually_exclusive_group()
    mode.add_argument("--verify-bq", action="store_true", help="Đọc và đối chiếu BigQuery")
    mode.add_argument(
        "--write-bq", action="store_true", help="Chuyển từ Final_08 đã xác minh. Cần xác nhận."
    )
    args = arg.parse_args(argv)
    with session(args.work) as run:
        process(run, args.result, verify_bq=args.verify_bq, write_bq=args.write_bq)


def append_sql(stage_table, day, n):
    """Thêm duy nhất một ngày trống, không can thiệp evaluation hoặc các kỳ cũ."""
    from datetime import date

    from .config import END

    check(type(day) is date and day > END and n > 0, "Ngày hoặc số dòng không phù hợp")
    columns = ", ".join(f"`{k}`" for k in PC)
    return f"""BEGIN TRANSACTION;
    SELECT IF(COUNT(*)=0,TRUE,ERROR('Date already exists')) AS empty_day
        FROM `{PRED}` WHERE `date`=DATE '{day}';
    INSERT INTO `{PRED}` ({columns}) SELECT {columns} FROM `{stage_table}` WHERE `date`=DATE '{day}';
    SELECT IF(COUNT(*)={n},TRUE,ERROR('Missing rows')) AS full_day
        FROM `{PRED}` WHERE `date`=DATE '{day}';
    COMMIT TRANSACTION;"""


def append_day(client, run, day, folder, hashes, stamp):
    import pyarrow.parquet as pq

    from .config import END, KEY, SIG, TZ, H

    check(
        day > END and run.signature == SIG and run.eval_version == "tv1_final22_refresh_v1",
        "Chỉ dùng Final_22 cho ngày sau kỳ đã chốt",
    )
    schema = schemas(client)[0]
    existing = query(client, f"SELECT COUNT(*) AS n FROM `{PRED}` WHERE `date`=DATE '{day}'")
    check(existing[0]["n"] == 0, "Ngày đã có dự báo. Giữ nguyên các bảng.")
    path = run.cache / "new_day.parquet"
    writer = None
    total = 0
    reference = None
    try:
        for h in H:
            file = folder / f"pred_{day}_{h}.parquet"
            check(sha(file) == hashes[file.name], "Tệp dự báo đã thay đổi")
            tab = pq.read_table(file)
            f = tab.to_pandas()
            ts = f.forecast_ts.dt.tz_convert(TZ)
            keys = f[KEY + ["forecast_ts"]]
            check(
                list(f) == PC
                and len(f) > 0
                and not f.isna().any().any()
                and f.date.eq(day).all()
                and ts.dt.date.eq(day).all()
                and f.created_at.eq(stamp).all()
                and f.model_version.eq(run.version).all()
                and ts.dt.floor("15min").eq(ts).all()
                and f.horizon_min.eq(h).all()
                and f.target_ts.eq(f.forecast_ts + pd.Timedelta(minutes=h)).all()
                and not keys.duplicated().any()
                and f.congestion_pred.between(0, 1).all()
                and (reference is None or keys.equals(reference)),
                "Khóa hoặc giá trị không khớp",
            )
            reference = keys
            if writer is None:
                writer = pq.ParquetWriter(path, tab.schema)
            writer.write_table(tab)
            total += len(f)
    finally:
        if writer is not None:
            writer.close()
    table = stage(client, schema, path, total)
    query(client, append_sql(table, day, total), cap=3_000_000_000, log=True)
    print("Đã thêm", total, "dự báo ngày", day, "và giữ nguyên bảng đánh giá.")


if __name__ == "__main__":
    main()
