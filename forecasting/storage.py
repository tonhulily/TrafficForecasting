"""Kiểm tra, lưu tệp cục bộ và kết nối BigQuery bằng thông tin xác thực mặc định."""

import hashlib
import json
import shutil
import uuid

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from .config import BAD, KEY, LOCATION, PROJECT, TZ, require


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda: f.read(8 * 2**20), b""):
            digest.update(part)
    return digest.hexdigest()


def write_json(path, obj):
    tmp = path.with_suffix(".partial_" + uuid.uuid4().hex)
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, default=str))
    tmp.replace(path)


def login():

    from google.cloud import bigquery

    return bigquery.Client(project=PROJECT, location=LOCATION)


def save_forecast(run, f, d, h, values, folder, created):
    result = pd.DataFrame(
        dict(
            date=pd.to_datetime(f.date).dt.date,
            forecast_ts=f.ts_15min,
            target_ts=f.ts_15min + pd.Timedelta(minutes=h),
            horizon_min=np.int64(h),
            osm_way_id=f.osm_way_id.astype("int64"),
            direction=f.direction.astype("int64"),
            congestion_pred=values,
            model_version=run.eval_version + "_" + run.signature[:12],
            created_at=created,
        )
    )
    require(
        h in (15, 30, 60)
        and result.date.eq(d).all()
        and result.forecast_ts.dt.tz_convert(TZ).dt.date.eq(d).all()
        and result.forecast_ts.dt.floor("15min").eq(result.forecast_ts).all()
        and not result.forecast_ts.dt.tz_convert(TZ).dt.date.isin(BAD).any()
        and not result.target_ts.dt.tz_convert(TZ).dt.date.isin(BAD).any()
        and result.congestion_pred.between(0, 1).all()
        and not result.isna().any().any()
        and not result.duplicated(KEY + ["forecast_ts"]).any(),
        "Dự báo lỗi hoặc trùng",
    )
    path = folder / f"pred_{d}_{h}.parquet"
    temp = run.cache / path.name
    result.to_parquet(temp, index=False, compression="zstd", coerce_timestamps="us")
    require(pq.ParquetFile(temp).metadata.num_rows == len(result), "Thiếu dòng Parquet")
    shutil.copyfile(temp, path)
    require(path.stat().st_size == temp.stat().st_size, "Bản sao trên Drive bị thiếu")
    temp.unlink()
    return dict(date=str(d), h=h, n=len(result), file=path.name)


def transfer(src, dst, sha=None):
    require(src.is_file(), f"Thiếu tệp {src}. Kiểm tra tài khoản Drive và thư mục Final.")
    dst.parent.mkdir(exist_ok=True, parents=True)
    part = dst.with_name(dst.name + ".part_" + uuid.uuid4().hex[:8])
    shutil.copyfile(src, part)
    require(
        part.stat().st_size == src.stat().st_size and (not sha or checksum(part) == sha),
        f"Tệp không khớp phiên bản đã kiểm chứng {src.name}",
    )
    part.replace(dst)
