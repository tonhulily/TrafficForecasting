"""Lấy Gold theo khoảng ngày, kiểm tra dữ liệu và tái sử dụng bộ nhớ đệm."""

import hashlib
import json
import shutil

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .config import (
    BAD,
    BEGIN,
    COLUMNS,
    END,
    EXCLUSION_REASON,
    INCIDENT,
    KEY,
    LABELS,
    LOCATION,
    MAX_BYTES,
    ORIGINAL,
    QUALITY,
    TABLE,
    TEST,
    TZ,
    dates,
    parser,
    require,
    session,
)
from .features import split_file
from .models import classes
from .storage import checksum, login, write_json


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
    if not run.force_read:
        # Bản Final trước chỉ bỏ hai ngày tháng 11. Khi khớp bảng, có thể lọc thêm ở bước split_file.
        legacy = {**meta, "exclude": ["2026-11-07", "2026-11-09"]}
        for spec in [meta, legacy]:
            candidate = run.data / (tag + "_" + cache_key(spec) + ".json")
            if not candidate.is_file():
                continue
            cache = json.loads(candidate.read_text())
            saved = run.data / cache["file"]
            if saved.is_file() and cache["meta"] == spec and saved.stat().st_size == cache["size"]:
                shutil.copyfile(saved, local)
                if checksum(local) == cache["sha256"]:
                    print(
                        tag,
                        "· dùng lại bản đã xác minh. Loại ngày sự cố khi tách dữ liệu.",
                        saved.name,
                    )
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


def audit_changes(run):
    diffs = []
    if not run.old.is_file():
        print("Thiếu Parquet cũ. Vẫn train được, bỏ qua đối chiếu nhãn giữa hai bản.")
        return pd.DataFrame()
    here = run.cache / "previous"
    try:
        old_copy = run.cache / "pre_fix.parquet"
        shutil.copyfile(run.old, old_copy)
        actual = checksum(old_copy)
        if actual != ORIGINAL:
            print("Bản sao cũ không trùng tệp của v2. Không dùng để chấm song song.")
            return pd.DataFrame()
        split_file(old_copy, here, TEST, END)
        old_copy.unlink()
        for d in dates(TEST, END):
            key = KEY + ["ts_15min"]
            cols = key + ["congestion"] + LABELS
            a, b = [
                pd.read_parquet(root / f"{d}.parquet", columns=cols) for root in [here, run.root]
            ]
            for frame in [a, b]:
                frame["ts_15min"] = pd.to_datetime(frame.ts_15min, utc=True)
            j = a.merge(b, on=key, suffixes=("_old", "_new"), how="inner", validate="one_to_one")
            morning = j.ts_15min.dt.tz_convert(TZ).dt.strftime("%H:%M").eq("07:30")
            m = j.loc[morning]
            for col in ["congestion"] + LABELS:
                x, y = [j[col + "_" + k].to_numpy("d", na_value=np.nan) for k in ["old", "new"]]
                ok = np.isfinite(x) & np.isfinite(y)
                diffs.append(
                    dict(
                        date=str(d),
                        field=col,
                        old_rows=len(a),
                        new_rows=len(b),
                        common=len(j),
                        only_old=len(a) - len(j),
                        only_new=len(b) - len(j),
                        both_values=int(ok.sum()),
                        gained=int((np.isnan(x) & np.isfinite(y)).sum()),
                        lost=int((np.isfinite(x) & np.isnan(y)).sum()),
                        common_0730=len(m),
                        old_mean_0730=m[col + "_old"].mean(),
                        new_mean_0730=m[col + "_new"].mean(),
                        changed=int((abs(x[ok] - y[ok]) > 2e-6).sum()),
                        changed_level=int((classes(x[ok]) != classes(y[ok])).sum()),
                        sum_abs_change=float(abs(x[ok] - y[ok]).sum()),
                    )
                )
        return pd.DataFrame(diffs)
    except Exception as err:
        print("Không đối chiếu được tệp cũ. Phần học vẫn dùng độc lập dữ liệu mới.", str(err)[:160])
        return pd.DataFrame()


def prepare(run):
    client = login()
    path, meta = read_gold(run, client, BEGIN, END, "train_eval", MAX_BYTES)
    info = split_file(path, run.root, BEGIN, END)
    slots, days = clean_audit(path)
    path.unlink()
    expected = dates(BEGIN, END)
    require(
        len(expected) == 38 and set(pd.to_datetime(days.date).dt.date) == set(expected),
        "Thiếu ngày hoặc có ngày đã loại",
    )
    require(not (run.root / f"{INCIDENT}.parquet").exists(), "Còn ngày sự cố trong dữ liệu đã tách")
    print(EXCLUSION_REASON)
    print("Số ngày hợp lệ", len(expected), "· số ngày chấm chính", len(dates(TEST, END)))
    print(
        "Biến chất lượng hiện có",
        [k for k in QUALITY if k in meta["meta"]["fields"]] or "không có cột bổ sung",
    )
    if info["missing_congestion"] or info["peak_null"]:
        print(
            "Lưu ý. Ô thiếu chỉ số bị loại khi học và chấm. Ô thiếu cờ giờ cao điểm chỉ vào nhóm cả ngày."
        )
    changes = audit_changes(run)
    msg = "Không có cột share_tomtom_derived. Kiểm tra phiên bản Gold với TV2."
    if "with_derived" in days:
        n = int(days.with_derived.sum())
        msg = f"{n:,} ô có TomTom suy từ tốc độ, trên {int(days.n.sum()):,} ô."
        if (days.with_derived == 0).any():
            msg += " Có ngày không thấy ô nào được suy, cần đối chiếu đồng bộ."
    print(msg)
    if not changes.empty:
        c = changes.query("field=='congestion'")
        print(
            "Trên khóa chung của sáu ngày hợp lệ, số giá trị đổi",
            int(c.changed.sum()),
            "· số đổi mức",
            int(c.changed_level.sum()),
        )
        print("Chỉ số trung bình lúc 07:30 · cùng mã đoạn, chiều và giờ")
        print(c[["date", "common_0730", "old_mean_0730", "new_mean_0730"]].round(4))
        if c.changed.sum() == 0 and c.gained.sum() + c.lost.sum() == 0:
            msg += " CẢNH BÁO. Không thấy thay đổi chỉ số trên khóa chung của tuần cũ."
            print(msg)
    select = [
        k
        for k in ["date", "slot", "n", "zero_pct", "mean_congestion", "with_derived_pct"]
        if k in slots
    ]
    print("Tình trạng lúc 07:30 trong sáu ngày hợp lệ.")
    print(
        slots[(slots.slot == "07:30") & (slots.date.astype(str) >= "2026-12-09")][select].round(4)
    )
    write_json(
        run.out / "snapshot.json",
        dict(snapshot=meta, quality=info, note=msg, exclusion=EXCLUSION_REASON, days_used=expected),
    )
    for k, t in [("slots", slots), ("days", days), ("changes", changes)]:
        t.to_csv(run.out / (k + ".csv"), index=False)
    return client, meta, info, slots, days, changes, msg


def main(argv=None):
    arg = parser("Đọc và lưu bộ dữ liệu học từ Gold", train=True)
    arg.add_argument("--force-read", action="store_true", help="Bỏ qua bản lưu đã kiểm tra")
    args = arg.parse_args(argv)
    with session(args, "09_15_bo_10") as run:
        _, meta = read_gold(run, login(), BEGIN, END, "train_eval", MAX_BYTES)
        print("Đã kiểm tra", meta["n"], "dòng tại", run.data / meta["file"])


if __name__ == "__main__":
    main()
