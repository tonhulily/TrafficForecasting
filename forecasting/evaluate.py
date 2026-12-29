"""Đánh giá hồi cứu trên các đích sạch và xuất hai bảng Final_22."""

import json
import uuid
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd

from .config import (
    EC,
    END,
    EXPECTED,
    KEY,
    OLD_CREATED,
    ORIG_SIG,
    REF_FOLDER,
    REF_VERSION,
    TEST,
    H,
    dates,
    parser,
    require,
    session,
)
from .extract import inputs_for_test
from .models import classes, restore
from .predict import forecast_days
from .storage import checksum, save_forecast, transfer, write_json
from .validation import verify_daily, verify_eval

old = "Final_08"
new = "Final_22"


def old_forecast(path, f, d, h):
    p = pd.read_parquet(path)
    require(
        len(p) == len(f)
        and p.model_version.eq(REF_VERSION + "_" + ORIG_SIG[:12]).all()
        and p.horizon_min.eq(h).all()
        and p.date.eq(d).all()
        and p.congestion_pred.between(0, 1).all()
        and p.created_at.eq(pd.Timestamp(OLD_CREATED)).all(),
        f"Dự báo cũ sai số dòng hoặc phiên bản {path.name}",
    )
    p = p.sort_values(KEY + ["forecast_ts"], ignore_index=True)
    t = pd.to_datetime(p.forecast_ts, utc=True)
    require(
        all(np.array_equal(f[c].to_numpy(), p[c].to_numpy()) for c in KEY)
        and (f.ts_15min == t).all()
        and (p.target_ts == t + pd.Timedelta(minutes=h)).all(),
        f"Hai bản không khớp khóa ngày {d} và tầm {h}. Dừng so sánh.",
    )
    return p.congestion_pred.to_numpy("d"), p.created_at.iloc[0]


def metric_rows(state, day, h, unit, y, peak, values):
    actual = classes(y)
    for scope, sel in [("ca_ngay", np.ones(len(y), bool)), ("cao_diem", peak)]:
        a = actual[sel]
        require(len(a) > 0, "Thiếu lượt chấm hợp lệ " + str((day, h, unit, scope)))
        for k, b in values.items():
            require(np.isfinite(b).all(), "Dự báo có giá trị trống")
            err = b[sel] - y[sel]
            pred = classes(b[sel])
            cm = np.bincount(4 * a + pred, minlength=16).reshape(4, 4)
            data = dict(date=str(day), h=h, unit=unit, scope=scope, model=k)
            state["counts"].append(
                dict(
                    **data,
                    n=len(a),
                    ae=np.abs(err).sum(),
                    se=(err**2).sum(),
                    correct=np.trace(cm),
                    actual=cm[3, :].sum(),
                    reported=cm[:, 3].sum(),
                    hit=cm[3, 3],
                    severe=(np.abs(a - pred) >= 2).sum(),
                )
            )
            if k in (old, new):
                for i, j in np.ndindex(4, 4):
                    state["confusions"].append(dict(**data, actual=i, predicted=j, n=cm[i, j]))


def score(state, d, h, f, y, values):
    ok = np.isfinite(y)
    require(ok.any() and ((y[ok] >= 0) & (y[ok] <= 1)).all(), "Không có nhãn sạch")
    peak = f.is_peak.to_numpy(bool)[ok]
    z = {k: b[ok] for k, b in values.items()}
    metric_rows(state, d, h, "doan", y[ok], peak, z)
    names = f.loc[ok, "road_name"].astype("string").str.strip().replace("", pd.NA)
    detail = pd.DataFrame(
        dict(road=names.array, ts=f.loc[ok, "ts_15min"].array, peak=peak, y=y[ok], **z)
    )
    grp = detail.groupby(["road", "ts"], dropna=True, observed=True, sort=False)
    roads = grp[["y", *z]].mean()
    metric_rows(
        state,
        d,
        h,
        "duong",
        roads.y.to_numpy("d"),
        grp.peak.max().to_numpy(bool),
        {k: roads[k].to_numpy("d") for k in z},
    )
    state["coverage"].append(
        dict(
            date=str(d),
            h=h,
            origins=len(f),
            matched=ok.sum(),
            excluded=len(f) - ok.sum(),
            named=names.notna().sum(),
            road_groups=len(roads),
        )
    )


def summary(detail, keys):
    z = detail.groupby(keys, as_index=False, sort=True)[
        ["n", "ae", "se", "correct", "actual", "reported", "hit", "severe"]
    ].sum()
    z["mae"] = z.ae / z.n
    z["rmse"] = np.sqrt(z.se / z.n)
    z["accuracy_pct"] = 100 * z.correct / z.n
    z["recall_jam_pct"] = 100 * z.hit / z.actual.replace(0, np.nan)
    z["precision_jam_pct"] = 100 * z.hit / z.reported.replace(0, np.nan)
    return z


def paired(a, keys):
    x = a.loc[a.model == old].set_index(keys).sort_index()
    y = a.loc[a.model == new].set_index(keys).sort_index()
    require(
        x.index.equals(y.index) and x.n.equals(y.n) and x.actual.equals(y.actual), "Lệch mẫu chấm"
    )
    return pd.DataFrame(
        dict(
            n=x.n,
            mae_08=x.mae,
            mae_22=y.mae,
            mae_gain_pct=100 * (x.mae - y.mae) / x.mae.replace(0, np.nan),
            acc_08_pct=x.accuracy_pct,
            acc_22_pct=y.accuracy_pct,
            diff_acc_pp=y.accuracy_pct - x.accuracy_pct,
            recall_08_pct=x.recall_jam_pct,
            recall_22_pct=y.recall_jam_pct,
            precision_08_pct=x.precision_jam_pct,
            precision_22_pct=y.precision_jam_pct,
        )
    ).reset_index()


def build_table(by, created):
    a = by[by.model != "Final_08"].copy()
    a["granularity"] = a.unit
    a["model"] = a.model.map(
        {
            "Final_22": "final_index",
            "giu_nguyen": "giu_nguyen_hien_tai",
            "lich_su_22": "trung_binh_lich_su",
        }
    )
    a["scope"] = a.scope.map({"ca_ngay": "cả ngày", "cao_diem": "giờ cao điểm"})
    a["horizon_min"] = a.h.astype("int64")
    a["n"] = a.n.astype("int64")
    for k, v in [
        ("trung_dung_muc", "accuracy_pct"),
        ("bat_duoc_ca_tac", "recall_jam_pct"),
        ("bao_tac_la_dung", "precision_jam_pct"),
    ]:
        a[k] = a[v] / 100
    a["eval_start"], a["eval_end"], a["created_at"] = TEST, END, created
    a = a[EC]
    require(
        len(a) == 36 and not a.isna().any().any() and not a.duplicated(list(a.columns[:4])).any(),
        "Sai bảng điểm",
    )
    require(
        a.n.gt(0).all()
        and a.groupby(["granularity", "horizon_min", "scope"]).n.nunique().eq(1).all()
        and all(a[c].between(0, 1).all() for c in a.columns[5:10]),
        "Điểm ngoài miền hoặc lệch mẫu",
    )
    return a


def save_report(run, by, pooled, daily, state, source, compare_old):
    frames = {
        "chi_so_gop": pooled,
        "theo_tam": by,
        "theo_ngay": daily,
        "ma_tran": pd.DataFrame(state["confusions"]),
        "do_phu": pd.DataFrame(state["coverage"]),
    }
    if compare_old:
        frames["so_sanh"] = paired(pooled, ["unit", "scope"])
        frames["so_sanh_theo_tam"] = paired(by, ["unit", "scope", "h"])
        print(frames["so_sanh"].round(5).to_string(index=False))
    metadata = dict(
        trial=run.signature,
        reference=ORIG_SIG if compare_old else None,
        reference_created=OLD_CREATED if compare_old else None,
        periods=dict(
            fit_until="2026-12-15",
            stop="16–18/12",
            blend="19–22/12",
            refit_until="2026-12-22",
            test="23–28/12",
        ),
        excluded="07/11, 09/11, 10/12/2026",
        models=run.settings,
        observation_sha256=source["sha256"],
        truth="Chỉ chấm đích sạch của cùng đoạn và chiều đến hết ngày 28/12.",
    )
    name = "TV1_So_sanh_08_22.zip" if compare_old else "TV1_Danh_gia_22.zip"
    with zipfile.ZipFile(run.out / name, "w", zipfile.ZIP_DEFLATED) as z:
        for k, t in frames.items():
            z.writestr(k + ".csv", t.to_csv(index=False).encode("utf-8-sig"))
        z.writestr(
            "thong_tin.json", json.dumps(metadata, ensure_ascii=False, indent=2, default=str)
        )
        if (run.store / "labels_train.csv").exists():
            z.write(run.store / "labels_train.csv", "kiem_tra_nhan_hoc.csv")
        z.writestr(
            "doc_truoc.txt",
            "Các cột _pct tính theo %. Tổng gộp tính theo số lượt hợp lệ. "
            "Định danh của lần chạy nằm trong thong_tin.json. "
            "Bảng evaluation.parquet dùng tỷ lệ 0–1.",
        )


def evaluate(run, model_dir=None, compare_old=True):
    official = model_dir is None
    restore(run, model_dir)
    source = inputs_for_test(run, official)
    created = pd.Timestamp.now(tz="UTC").floor("us")
    state = {"counts": [], "confusions": [], "coverage": []}
    for d, h, f, values, y in forecast_days(run, dates(TEST, END), scoring=True):
        if compare_old:
            name = f"pred_{d}_{h}.parquet"
            reference, _ = old_forecast(run.home / REF_FOLDER / "23_28" / name, f, d, h)
            values = {old: reference, **values}
        score(state, d, h, f, y, values)
        run.items.append(save_forecast(run, f, d, h, values[new], run.out, created))
        if h == H[-1]:
            print(d, "đã dự báo và chấm 3 tầm", flush=True)

    raw = pd.DataFrame(state["counts"])
    by = summary(raw, ["unit", "scope", "h", "model"])
    pooled = summary(raw, ["unit", "scope", "model"])
    daily = summary(raw, ["date", "unit", "scope", "h", "model"])
    table = build_table(by, created)
    if official:
        require(
            {(x["date"], x["h"]): x["n"] for x in run.items}
            == {(str(d), h): n for (d, h), n in EXPECTED.items()},
            "Số dự báo khác báo cáo",
        )
        verify_eval(table, created)
        if compare_old:
            verify_daily(daily, pd.DataFrame(state["coverage"]))
            print("Đã khớp 288 nhóm theo ngày và 18 nhóm độ phủ.")
    save_report(run, by, pooled, daily, state, source, compare_old)
    table.to_parquet(run.out / "evaluation.parquet", index=False, coerce_timestamps="us")
    table.to_csv(run.out / "evaluation.csv", index=False, encoding="utf-8-sig")
    files = sorted(run.out.glob("*"))
    hashes = {p.name: checksum(p) for p in files}
    meta = dict(
        first=TEST,
        last=END,
        model=run.signature,
        eval_version=run.eval_version,
        model_version=run.version,
        used=dates(TEST, END),
        predictions=run.items,
        source=source,
        sha256=hashes,
        created_at=created,
        n_eval=36,
        total=sum(x["n"] for x in run.items),
        tested_until=END,
    )
    dest = run.store.parent / ("dashboard_" + run.runid + "_" + uuid.uuid4().hex[:6]) / "23_28"
    dest.mkdir(parents=True, exist_ok=False)
    for p in files:
        transfer(p, dest / p.name, hashes[p.name])
    write_json(dest / "complete.json", meta)
    print(
        table.query("scope=='cả ngày' and model=='final_index'")[
            ["granularity", "horizon_min", "n", "mae", "trung_dung_muc"]
        ]
        .round(6)
        .to_string(index=False)
    )
    print("Đã lưu", meta["total"], "dự báo, 36 dòng đánh giá tại", dest)
    print("Không ghi BigQuery.")
    return dest


def main(argv=None):
    arg = parser("Dùng lại checkpoint, tính dự báo 23–28/12 và so sánh trên cùng các khóa")
    arg.add_argument("--model-dir", type=Path, help="Thư mục models của lần học lại")
    arg.add_argument(
        "--without-reference",
        action="store_true",
        help="Bỏ so sánh với Final_08, vẫn chấm hai phương pháp cơ sở",
    )
    args = arg.parse_args(argv)
    with session(args.work) as run:
        return evaluate(run, args.model_dir, not args.without_reference)


if __name__ == "__main__":
    main()
