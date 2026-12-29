"""Đối chiếu số đo tổng hợp của Colab. Không lưu dữ liệu dự báo trong Git."""

import hashlib
import json
import shutil
from datetime import date

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from .config import DAYS, EC, EXPECTED, NEW, OBS_SHA, OLD_CREATED, PC, SIG, TZ, require
from .storage import checksum as sha

OLD_STAMP = pd.Timestamp(OLD_CREATED)
check = require
EVAL_DIGEST = "c694ae7b107b3149bcc542924dadf469886c365d01fdf5351bac951b26de6386"
DAILY_DIGEST = "0bcb3339e3eb48594da1f0a180582c465c4600db0239ac3b111181383732e0b1"


def digest(rows):
    return hashlib.sha256(
        json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def eval_digest(frame):
    # Chuẩn hóa thứ tự và làm tròn sai số dấu phẩy động giữa CSV, Arrow và BigQuery.
    return digest(
        [
            [*row[:4], int(row[4]), *[format(float(x), ".8f") for x in row[5:]]]
            for row in frame[EC[:10]].sort_values(EC[:4]).itertuples(index=False, name=None)
        ]
    )


def daily_digest(frame, coverage):
    result = []
    for x in frame.sort_values(["date", "unit", "scope", "h", "model"]).itertuples():
        result.append(
            [
                str(x.date),
                x.unit,
                x.scope,
                x.h,
                x.model,
                *[int(y) for y in (x.n, x.correct, x.actual, x.reported, x.hit, x.severe)],
                format(x.ae / x.n, ".8f"),
                format(x.se / x.n, ".8f"),
            ]
        )
    for x in coverage.sort_values(["date", "h"]).itertuples():
        result.append([str(x.date), x.h, x.origins, x.matched, x.excluded, x.named, x.road_groups])
    return digest(result)


def verify_daily(frame, coverage):
    check(
        len(frame) == 288 and len(coverage) == 18 and daily_digest(frame, coverage) == DAILY_DIGEST,
        "Kết quả theo ngày không khớp 288 nhóm và 18 nhóm độ phủ của báo cáo",
    )


def utc(t):
    z = pd.Timestamp(t)
    check(not pd.isna(z) and z.tzinfo is not None, "Thiếu dấu giờ UTC")
    return z.tz_convert("UTC")


def verify_eval(a, stamp):
    check(
        list(a.columns) == EC and len(a) == 36 and not a.isna().any().any(),
        "Bảng đánh giá thiếu dòng, thiếu cột hoặc có ô trống.",
    )
    check(
        a.eval_start.eq(DAYS[0]).all()
        and a.eval_end.eq(DAYS[-1]).all()
        and a.created_at.map(utc).eq(stamp).all(),
        "Bảng đánh giá không khớp thời gian hoặc kỳ.",
    )
    check(not a.duplicated(EC[:4]).any() and a.n.gt(0).all(), "Sai khóa hoặc số mẫu")
    check(all(a[k].between(0, 1).all() for k in EC[5:10]), "Chỉ số ngoài miền")
    check(eval_digest(a) == EVAL_DIGEST, "Bảng đánh giá khác kết quả 36 nhóm đã công bố")


def prepare(folder, cache):
    manifest = folder / "complete.json"
    check(
        manifest.is_file(),
        f"Không tìm thấy {manifest}. Kiểm tra đúng Drive và đúng thư mục đã chạy thành công.",
    )
    meta = json.loads(manifest.read_text(encoding="utf-8"))
    check(
        meta["model"] == SIG
        and meta["model_version"] == NEW
        and meta["eval_version"] == NEW.rsplit("_", 1)[0]
        and meta["source"]["sha256"] == OBS_SHA,
        "Sai phiên bản hoặc nguồn kiểm chứng.",
    )
    check(
        meta["used"] == list(map(str, DAYS))
        and meta["first"] == str(DAYS[0])
        and meta["last"] == str(DAYS[-1])
        and meta["tested_until"] == str(DAYS[-1])
        and meta["total"] == sum(EXPECTED.values())
        and meta["n_eval"] == 36,
        "Sai kỳ hoặc tổng số dòng trong complete.json.",
    )
    entries = meta["predictions"]
    check(
        len(entries) == 18
        and {(date.fromisoformat(r["date"]), r["h"]): r["n"] for r in entries} == EXPECTED,
        "Sai danh sách ngày và tầm.",
    )
    stamp = utc(meta["created_at"])
    check(stamp > OLD_STAMP and stamp.floor("us") == stamp, "Dấu thời gian mới không hợp lệ.")

    def copy_checked(name):
        src = folder / name
        check(src.is_file(), f"Thiếu {name}")
        tmp = cache / name
        shutil.copyfile(src, tmp)
        check(sha(tmp) == meta["sha256"][name], f"Dữ liệu tệp {name} đã thay đổi.")
        return tmp

    ev = copy_checked("evaluation.parquet")
    a = pd.read_parquet(ev)
    verify_eval(a, stamp)
    pred = cache / "final22.parquet"
    writer = None
    sums = {}
    try:
        for j, r in enumerate(entries, 1):
            day = date.fromisoformat(r["date"])
            h = r["h"]
            name = f"pred_{day}_{h}.parquet"
            check(name == r["file"], "Tên tệp dự báo không khớp")
            tmp = copy_checked(name)
            f = pd.read_parquet(tmp)
            check(
                list(f) == PC and len(f) == EXPECTED[day, h] and not f.isna().any().any(),
                f"Sai cấu trúc {name}",
            )
            local = f.forecast_ts.dt.tz_convert(TZ)
            check(
                f.model_version.eq(NEW).all()
                and f.created_at.eq(stamp).all()
                and f.horizon_min.eq(h).all()
                and f.date.eq(day).all()
                and local.dt.date.eq(day).all()
                and local.dt.floor("15min").eq(local).all()
                and (f.forecast_ts + pd.Timedelta(minutes=h)).eq(f.target_ts).all()
                and f.congestion_pred.between(0, 1).all()
                and not f.duplicated(
                    ["forecast_ts", "osm_way_id", "direction", "horizon_min"]
                ).any(),
                f"Sai dữ liệu hoặc trùng khóa {name}",
            )
            sums[day, h] = float(f.congestion_pred.sum())
            tab = pa.Table.from_pandas(f, preserve_index=False).replace_schema_metadata()
            if writer is None:
                writer = pq.ParquetWriter(pred, tab.schema, compression="snappy")
            writer.write_table(tab)
            del tab, f, local
            tmp.unlink()
            if j % 3 == 0:
                print(f"Đã kiểm tra {j}/18 tệp", flush=True)
    finally:
        if writer is not None:
            writer.close()
    check(
        pq.ParquetFile(pred).metadata.num_rows == sum(EXPECTED.values()), "Tệp nạp thiếu dữ liệu."
    )
    print("Phiên bản mới", NEW, "·", stamp.tz_convert(TZ))
    print(f"Đã đối chiếu {sum(EXPECTED.values()):,} dự báo và đủ 36 dòng đánh giá với báo cáo.")
    print(
        a.loc[
            a.model.eq("final_index") & a.scope.eq("cả ngày"),
            ["granularity", "horizon_min", "n", "mae", "trung_dung_muc"],
        ]
        .round(6)
        .to_string(index=False)
    )
    return dict(stamp=stamp, files=[pred, ev], digests=[sha(pred), sha(ev)], sums=sums)
