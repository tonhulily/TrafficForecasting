"""Lấy Gold theo khoảng ngày, kiểm tra dữ liệu và tái sử dụng bộ nhớ đệm."""

import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .config import (
    BAD,
    BEGIN,
    COLUMNS,
    DAY,
    END,
    EXPECTED,
    LABELS,
    LOCATION,
    MAX_BYTES,
    OBS_SHA,
    REF_FOLDER,
    TABLE,
    TEST,
    TRAIN_CACHES,
    TZ,
    VALID,
    dates,
    parser,
    require,
    session,
)
from .features import split_file
from .storage import checksum, login, transfer, write_json


def read_gold(run, client, first, last, tag, budget):
    from google.cloud import bigquery as bq

    run.data.mkdir(exist_ok=True, parents=True)
    tb = client.get_table(TABLE)
    fields = {c.name for c in tb.schema}
    required = COLUMNS + ([] if tag.startswith("refresh_") else LABELS) + ["imputed_share"]
    require(set(required) <= fields, "Gold thiếu cột " + str(sorted(set(required) - fields)))
    extra = [
        k
        for k in ["share_tomtom_derived", "share_both_sources", "here_quality", "n_obs_5min"]
        if k in fields
    ]
    cols = required + extra
    meta = dict(
        source=TABLE,
        modified=tb.modified.isoformat(),
        first=str(first),
        last=str(last),
        fields=cols,
        exclude=[str(d) for d in sorted(BAD)],
        filter="imputed_share=0",
    )

    def cache_key(spec):
        return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()[:20]

    stamp = cache_key(meta)
    side = run.data / (tag + "_" + stamp + ".json")
    local = run.cache / (tag + ".parquet")
    if not run.force_read and side.is_file():
        cache = json.loads(side.read_text())
        saved = run.data / cache["file"]
        if (
            saved.parent == run.data
            and saved.is_file()
            and cache["meta"] == meta
            and saved.stat().st_size == cache["size"]
        ):
            shutil.copyfile(saved, local)
            if checksum(local) == cache["sha256"]:
                print(tag, "· dùng lại bản đã xác minh", saved.name)
                return local, {**cache, "cached": True, "read_bytes": 0}
    sql = (
        "SELECT " + ",".join("`" + c + "`" for c in cols) + " FROM `" + TABLE + "` "
        "WHERE `date` BETWEEN @first AND @last AND `date` NOT IN (DATE '2026-11-07',DATE '2026-11-09',DATE '2026-12-10') "
        "AND imputed_share = 0"
    )
    params = [
        bq.ScalarQueryParameter("first", "DATE", first),
        bq.ScalarQueryParameter("last", "DATE", last),
    ]
    dry = bq.QueryJobConfig(dry_run=True, use_query_cache=False, query_parameters=params)
    sz = client.query(sql, job_config=dry).total_bytes_processed
    require(
        sz is not None and 0 <= sz <= budget,
        f"Không xác định được chi phí hoặc vượt giới hạn {budget} byte. Ước tính {sz}.",
    )
    print(
        "Bảng sửa lần cuối",
        tb.modified,
        "· ước tính",
        round(sz / 1e9, 3),
        "GB · trần",
        round(budget / 1e9, 2),
        "GB",
        flush=True,
    )
    cfg = bq.QueryJobConfig(
        maximum_bytes_billed=budget, query_parameters=params, use_query_cache=False
    )
    job = client.query(sql, job_config=cfg)
    it = job.result(page_size=50000)

    def download(stream):
        writer = None
        n = 0
        try:
            for batch in stream:
                if writer is None:
                    writer = pq.ParquetWriter(local, batch.schema, compression="zstd")
                writer.write_table(pa.Table.from_batches([batch]))
                n += len(batch)
                if n // 2000000 != (n - len(batch)) // 2000000:
                    print("Đã tải", n, "dòng", flush=True)
        finally:
            if writer is not None:
                writer.close()
        require(n > 0 and n == it.total_rows, "Kết quả trống hoặc tải thiếu")
        return n

    try:
        from google.cloud import bigquery_storage

        with bigquery_storage.BigQueryReadClient() as reader:
            n = download(
                it.to_arrow_iterable(bqstorage_client=reader, max_stream_count=2, max_queue_size=3)
            )
    except Exception as err:
        print("Chuyển sang tải thường từ cùng kết quả BigQuery.", type(err).__name__, flush=True)
        again = client.get_job(job.job_id, location=LOCATION).result(page_size=50000)
        n = download(again.to_arrow_iterable(bqstorage_client=None))
    require(
        client.get_table(TABLE).modified == tb.modified,
        "Bảng đổi trong lúc tải. Hãy chạy lại sau khi đồng bộ xong.",
    )
    digest = checksum(local)
    dest = run.data / (tag + "_" + stamp + "_" + digest[:16] + ".parquet")
    if not dest.exists() or checksum(dest) != digest:
        tmp = run.data / (dest.stem + "." + run.runid + ".partial")
        shutil.copyfile(local, tmp)
        require(checksum(tmp) == digest, "Drive chưa ghi đủ")
        tmp.replace(dest)
    info = dict(
        meta=meta,
        sha256=digest,
        size=dest.stat().st_size,
        file=dest.name,
        n=n,
        bytes_est=sz,
        read_bytes=int(job.total_bytes_billed or 0),
        cached=False,
    )
    write_json(side, info)
    return local, info


def clean_audit(path):
    pf = pq.ParquetFile(path)
    optional = [
        k
        for k in ["share_tomtom_derived", "n_obs_5min", "share_both_sources", "here_quality"]
        if k in pf.schema_arrow.names
    ]
    chunks = []
    for batch in pf.iter_batches(
        batch_size=240000, columns=["date", "ts_15min", "congestion", "imputed_share"] + optional
    ):
        a = batch.to_pandas()
        a = a.loc[~pd.to_datetime(a.date).dt.date.isin(BAD)].copy()
        if a.empty:
            continue
        require(
            a.imputed_share.eq(0).fillna(False).all(), "Có ô không chứng minh được imputed_share=0"
        )
        a["zero"] = (a.congestion == 0).fillna(False).astype(int)
        a["n_with_congestion"] = a.congestion.notna().astype(int)
        a["slot"] = pd.to_datetime(a.ts_15min, utc=True).dt.tz_convert(TZ).dt.strftime("%H:%M")
        a["n"] = 1
        if "share_tomtom_derived" in a:
            a["with_derived"] = a.share_tomtom_derived.gt(0).fillna(False).astype(int)
            require(
                a.share_tomtom_derived.dropna().between(0, 1).all(),
                "share_tomtom_derived ngoài [0,1]",
            )
        for k in optional:
            a[k + "_n"] = a[k].notna().astype(int)
        chunks.append(
            a.drop(columns=["ts_15min", "imputed_share"])
            .groupby(["date", "slot"], as_index=False)
            .sum(numeric_only=True)
        )
    u = pd.concat(chunks).groupby(["date", "slot"], as_index=False).sum(numeric_only=True)

    def rates(x):
        x = x.copy()
        x["zero_pct"] = 100 * x.zero / x.n_with_congestion.replace(0, np.nan)
        x["mean_congestion"] = x.congestion / x.n_with_congestion.replace(0, np.nan)
        for k in optional:
            x["avg_" + k] = x[k] / x[k + "_n"].replace(0, np.nan)
        if "with_derived" in x:
            x["with_derived_pct"] = 100 * x.with_derived / x.n
        return x

    return rates(u), rates(u.groupby("date", as_index=False).sum(numeric_only=True))


def training_sources(run, from_gold=False):
    """Hai phần có nhãn. Không mở tệp 23–28/12 khi học."""
    if not from_gold:
        return [(run.home / "data" / s["file"], s) for s in TRAIN_CACHES]
    client = login()
    result = []
    for start, end, tag in [(BEGIN, VALID - DAY, "train22"), (VALID, TEST - DAY, "valid22")]:
        _, info = read_gold(run, client, start, end, tag, MAX_BYTES)
        result.append((run.data / info["file"], info))
    return result


def split_verified(run, source, first, last, labels=True):
    path, info = source
    require(
        path.is_file() and path.stat().st_size == info["size"], f"Thiếu hoặc sai kích thước {path}"
    )
    local = run.cache / "verified.parquet"
    transfer(path, local, info["sha256"])
    require(pq.ParquetFile(local).metadata.num_rows == info["n"], "Sai số dòng nguồn")
    split_file(local, run.root, first, last, evaluation=labels)
    local.unlink()


def inputs_for_test(run, official=True):
    """Giữ riêng 16–22/12. Chỉ dùng phần 23–28/12 của tệp refresh để chấm."""
    if official:
        training = {"from_gold": False, "sources": TRAIN_CACHES}
    else:
        training = json.loads((run.store / "sources.json").read_text())
    history = training["sources"][1]
    if training["from_gold"]:
        folder = run.data
        _, data = read_gold(run, login(), TEST, END, "refresh_test22", MAX_BYTES)
    else:
        folder = run.home / "data"
        manifest = run.home / REF_FOLDER / "23_28" / "complete.json"
        data = json.loads(manifest.read_text())["source"]
        require(
            data["sha256"] == OBS_SHA
            and data["meta"]["first"] == str(VALID)
            and data["meta"]["last"] == str(END)
            and data["meta"]["filter"] == "imputed_share=0",
            "Sai nguồn 23–28/12 trong báo cáo",
        )
    for s in [history, data]:
        require(Path(s["file"]).name == s["file"], "Tên tệp không hợp lệ")
    split_verified(run, (folder / history["file"], history), VALID, TEST - DAY, False)
    split_verified(run, (folder / data["file"], data), TEST, END, False)
    if official:
        for d in dates(TEST, END):
            q = pq.ParquetFile(run.root / f"{d}.parquet")
            require(
                q.metadata.num_rows == EXPECTED[d, 15]
                and not set(LABELS) & set(q.schema_arrow.names),
                f"Số quan sát hoặc cột kiểm tra sai ngày {d}",
            )
    return data


def main(argv=None):
    arg = parser("Đọc Gold để chuẩn bị dữ liệu học Final_22")
    arg.add_argument("--force-read", action="store_true", help="Bỏ qua bộ nhớ đệm")
    args = arg.parse_args(argv)
    with session(args.work) as run:
        run.force_read = args.force_read
        for path, spec in training_sources(run, True):
            print(spec["n"], "dòng", path)


if __name__ == "__main__":
    main()
