"""Đối chiếu dữ liệu trước khi nạp. Thay các ngày đã chọn trong một giao dịch BigQuery."""

import json
import shutil
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .config import BAD, FINAL_SIGNATURE, KEY, LOCATION, PROJECT, TZ, H, require
from .storage import checksum, login

P_COLS = "date forecast_ts target_ts horizon_min osm_way_id direction congestion_pred model_version created_at".split()
E_COLS = "granularity model horizon_min scope n mae rmse trung_dung_muc bat_duoc_ca_tac bao_tac_la_dung eval_start eval_end created_at".split()
P_TYPES = "DATE TIMESTAMP TIMESTAMP INT64 INT64 INT64 FLOAT64 STRING TIMESTAMP".split()
E_TYPES = "STRING STRING INT64 STRING INT64 FLOAT64 FLOAT64 FLOAT64 FLOAT64 FLOAT64 DATE DATE TIMESTAMP".split()
EV_MODELS = ["final_index", "giu_nguyen_hien_tai", "trung_binh_lich_su"]


def prepare_local(run, folder):
    import itertools

    manifest = json.loads((folder / "complete.json").read_text())
    require(
        manifest["model"] == run.signature
        and manifest["eval_version"] == run.eval_version
        and manifest["used"] == list(map(str, run.days)),
        "Sai mô hình hoặc phạm vi ngày",
    )
    rows = manifest["predictions"]
    keys = set(itertools.product(map(str, run.days), H))
    require(
        len(rows) == len(keys) and {(e["date"], e["h"]) for e in rows} == keys,
        "Danh sách không đủ ngày hoặc tầm",
    )
    dest = run.cache / "pred_to_load.parquet"
    ev = None
    w = None
    created = None
    try:
        for e in rows:
            d = date.fromisoformat(e["date"])
            h = e["h"]
            name = f"pred_{d}_{h}.parquet"
            require(e["file"] == name, "Sai tên tệp")
            f = pd.read_parquet(folder / name)
            require(
                list(f) == P_COLS and len(f) == e["n"] and len(f) > 0 and not f.isna().any().any(),
                f"Tệp thiếu dữ liệu {name}",
            )
            if created is None:
                created = f.created_at.iloc[0]
            require(
                f.created_at.eq(created).all()
                and f.model_version.eq(run.version).all()
                and f.horizon_min.eq(h).all(),
                "Trộn phiên bản dự báo",
            )
            local = f.forecast_ts.dt.tz_convert(TZ)
            require(
                f.date.eq(d).all()
                and local.dt.date.eq(d).all()
                and local.dt.floor("15min").eq(local).all(),
                "Sai ngày hoặc mốc dự báo",
            )
            require(
                (f.forecast_ts + pd.Timedelta(minutes=h)).eq(f.target_ts).all()
                and not f.target_ts.dt.tz_convert(TZ).dt.date.isin(BAD).any(),
                "Sai đích hoặc chạm ngày bị loại",
            )
            require(
                f.congestion_pred.between(0, 1).all()
                and not f.duplicated(["forecast_ts", *KEY]).any(),
                "Sai chỉ số hoặc trùng khóa",
            )
            tab = pa.Table.from_pandas(f, preserve_index=False).replace_schema_metadata()
            if w is None:
                w = pq.ParquetWriter(dest, tab.schema, compression="snappy")
            w.write_table(tab)
            del f, tab
    finally:
        if w is not None:
            w.close()
    expected = sum(e["n"] for e in rows)
    require(pq.ParquetFile(dest).metadata.num_rows == expected, "Bản sao cục bộ chưa đủ")
    if run.period == "09_15_bo_10" and run.signature == FINAL_SIGNATURE:
        require(expected == 8380356, "Số dự báo khác kết quả sáu ngày đã gửi")
    if run.evaluated:
        ev = run.cache / "eval_to_load.parquet"
        shutil.copyfile(folder / "evaluation.parquet", ev)
        a = pd.read_parquet(ev)
        require(
            list(a) == E_COLS
            and len(a) == 36
            and set(zip(a.granularity, a.model, a.horizon_min, a.scope))
            == set(itertools.product(["doan", "duong"], EV_MODELS, H, ["cả ngày", "giờ cao điểm"])),
            "Thiếu tổ hợp đánh giá",
        )
        require(
            a.created_at.eq(created).all()
            and a.eval_start.eq(run.days[0]).all()
            and a.eval_end.eq(run.days[-1]).all(),
            "Bảng đánh giá từ lần chạy khác",
        )
        require(
            a.n.gt(0).all() and all(a[k].between(0, 1).all() for k in E_COLS[5:10]),
            "Có chỉ số trống hoặc ngoài miền",
        )
        require(
            a.groupby(["granularity", "scope", "horizon_min"]).n.nunique().eq(1).all(),
            "Các mô hình lệch mẫu",
        )
        print(
            a.loc[
                (a.model == "final_index") & (a.scope == "cả ngày"),
                ["granularity", "horizon_min", "n", "mae", "trung_dung_muc"],
            ]
        )
    print(pd.DataFrame(rows).pivot(index="date", columns="h", values="n"))
    print(f"Đã kiểm tra {expected:,} dự báo và {36 if ev else 0} dòng đánh giá.", run.version)
    return dict(
        pred=dest,
        ev=ev,
        n=expected,
        mode=run.period,
        hashes={str(path): checksum(path) for path in [dest, ev] if path},
    )


DST = PROJECT + ".traffic_forecast"


def write_sql(run, stage_p, stage_e, n):
    days = ", ".join(f"DATE '{d}'" for d in run.days)
    where = f"`date` IN ({days})"

    def insert(dest, stage, cols):
        names = ", ".join(f"`{k}`" for k in cols)
        return f"INSERT INTO `{DST}.{dest}` ({names}) SELECT {names} FROM `{stage}`;"

    lines = [
        "BEGIN TRANSACTION;",
        f"DELETE FROM `{DST}.predictions` WHERE {where};",
        insert("predictions", stage_p, P_COLS),
    ]
    if stage_e:
        ev_where = (
            f"eval_start = DATE '{run.days[0]}' AND eval_end = DATE '{run.days[-1]}' "
            "AND model IN ('final_index','giu_nguyen_hien_tai','trung_binh_lich_su') "
            "AND granularity IN ('duong','doan') AND scope IN ('cả ngày','giờ cao điểm') AND horizon_min IN (15,30,60)"
        )
        lines += [
            f"DELETE FROM `{DST}.evaluation` WHERE {ev_where};",
            insert("evaluation", stage_e, E_COLS),
            f"SELECT IF(COUNT(*)=36, TRUE, ERROR('Sai so dong danh gia')) AS ok_eval FROM `{DST}.evaluation` WHERE {ev_where};",
        ]
    lines += [
        f"SELECT IF(COUNT(*)={int(n)}, TRUE, ERROR('Sai so dong du bao')) AS ok_pred FROM `{DST}.predictions` WHERE {where};",
        "COMMIT TRANSACTION;",
    ]
    return "\n".join(lines)


def publish(run, preview):
    from google.api_core.exceptions import NotFound
    from google.cloud import bigquery as bq

    require(
        run.period == preview["mode"] and bool(preview["ev"]) == run.evaluated,
        "Chế độ khác lần xem trước. Chạy lại từ đầu.",
    )
    for file, sha in preview["hashes"].items():
        require(checksum(Path(file)) == sha, "Dữ liệu thay đổi sau khi xem trước")
    client = login()
    try:
        ds = client.get_dataset(DST)
    except NotFound:
        ds = bq.Dataset(DST)
        ds.location = LOCATION
        ds = client.create_dataset(ds, exists_ok=True)
    require(ds.location.lower() == LOCATION, "Vị trí dataset không đúng")
    aliases = {"INTEGER": "INT64", "FLOAT": "FLOAT64"}

    def target(name, cols, types):
        full = DST + "." + name
        schema = [bq.SchemaField(k, t) for k, t in zip(cols, types)]
        try:
            tb = client.get_table(full)
        except NotFound:
            tb = bq.Table(full, schema=schema)
            if name == "predictions":
                tb.time_partitioning = bq.TimePartitioning(
                    type_=bq.TimePartitioningType.DAY, field="date"
                )
                tb.clustering_fields = ["osm_way_id", "horizon_min"]
            tb = client.create_table(tb, exists_ok=True)
        require(
            tb.table_type == "TABLE"
            and [(x.name, aliases.get(x.field_type, x.field_type)) for x in tb.schema]
            == list(zip(cols, types)),
            f"Cấu trúc {name} đang có khác hợp đồng, đã dừng.",
        )
        if name == "predictions":
            require(
                tb.time_partitioning
                and tb.time_partitioning.field == "date"
                and tb.time_partitioning.type_ == "DAY"
                and tb.clustering_fields == ["osm_way_id", "horizon_min"],
                "Bảng predictions có phân vùng hoặc cụm khác yêu cầu",
            )
        return tb.schema

    ps = target("predictions", P_COLS, P_TYPES)
    es = target("evaluation", E_COLS, E_TYPES) if run.evaluated else None
    stages = []

    def push_tmp(schema, path, count):
        tmp = DST + "._tv1_" + uuid.uuid4().hex
        st = bq.Table(tmp, schema=schema)
        st.expires = datetime.now(timezone.utc) + timedelta(hours=12)
        client.create_table(st)
        stages.append(tmp)
        job_config = bq.LoadJobConfig(
            source_format=bq.SourceFormat.PARQUET, write_disposition="WRITE_EMPTY"
        )
        with path.open("rb") as f:
            job = client.load_table_from_file(f, tmp, job_config=job_config, location=LOCATION)
            job.result()
        require(client.get_table(tmp).num_rows == count, "Nạp bảng tạm bị thiếu")
        return tmp

    try:
        sp = push_tmp(ps, preview["pred"], preview["n"])
        se = push_tmp(es, preview["ev"], 36) if run.evaluated else None
        sql = write_sql(run, sp, se, preview["n"])
        job = client.query(
            sql, location=LOCATION, job_config=bq.QueryJobConfig(maximum_bytes_billed=5_000_000_000)
        )
        print("Job thay dữ liệu", job.job_id)
        job.result()
        print(
            "Đã ghi thành công",
            DST,
            run.period,
            preview["n"],
            "dự báo",
            36 if run.evaluated else 0,
            "dòng đánh giá",
        )
    finally:
        for stage in stages:
            try:
                client.delete_table(stage, not_found_ok=True)
            except Exception as err:
                print("Chưa dọn được bảng tạm có hạn 12 giờ", stage, str(err)[:150])
