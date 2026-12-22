"""Chấm dự báo theo đoạn, theo đường và kiểm chứng tuần 16–22/12."""

import gc
import json
import zipfile
from datetime import date

import lightgbm as lgb
import numpy as np
import pandas as pd

from .config import (
    BAD,
    DAY,
    EXCLUSION_REASON,
    INCIDENT,
    NAMES,
    REV,
    SAVE_PREDICTIONS,
    TASKS,
    TEST,
    TZ,
    VALID,
    H,
    dates,
    parser,
    require,
    require_complete_period,
    session,
)
from .extract import clean_audit, read_gold
from .features import (
    Days,
    History,
    LevelHistory,
    Window,
    checked_labels,
    extend_base,
    make_features,
    matrix,
    past_links,
    split_file,
)
from .models import DIST, choice, classes, predict_booster, restore
from .storage import checksum, login, save_forecast, write_json


def table(y, z):
    return np.bincount(4 * y + z, minlength=16).reshape(4, 4)


def row_score(mat, errors=None):
    rec = dict(
        n=int(mat.sum()),
        correct=int(mat.trace()),
        severe=int(mat[DIST >= 2].sum()),
        extreme=int(mat[DIST == 3].sum()),
        actual=int(mat[3].sum()),
        reported=int(mat[:, 3].sum()),
        hit=int(mat[3, 3]),
        ae=np.nan,
        se=np.nan,
    )
    if errors is not None:
        rec.update(ae=float(abs(errors).sum()), se=float(np.square(errors).sum()))
    return rec


def confusion_rows(rec, model, mat):
    return [
        {**rec, "model": model, "actual": i, "pred": j, "n": int(mat[i, j])}
        for i in range(4)
        for j in range(4)
    ]


def road_eval(f, ix, y, zscore, peak, meta, rows, roads):
    named = f.iloc[ix].road_name.astype("string").str.strip().replace("", pd.NA)
    df = pd.DataFrame(
        dict(
            road=named.array,
            t=f.ts_15min.iloc[ix].array,
            way=f.osm_way_id.iloc[ix].to_numpy(),
            peak=peak,
            y=y,
            jam=y >= 0.6,
            **zscore,
        )
    )
    for k in ["reg_score", "reg_now", "final_index"]:
        df[k + "_right"] = classes(zscore[k]) == classes(y)
    g = df.groupby(["road", "t"], sort=False, observed=True, dropna=True)
    agg = g[["y", *zscore, "reg_score_right", "reg_now_right", "final_index_right"]].mean()
    agg["peak"] = g.peak.max()
    agg["any_jam"] = g.jam.max()
    agg["ways"] = g.way.nunique()
    agg["pairs"] = g.size()
    for sc, a in [("all", agg), ("peak", agg.loc[agg.peak])]:
        t = a.y.to_numpy()
        yt = classes(t)
        for name in zscore:
            p = a[name].to_numpy()
            rows.append(
                dict(
                    **meta,
                    unit="road",
                    scope=sc,
                    model=name,
                    **row_score(table(yt, classes(p)), p - t),
                )
            )
        if sc != "all":
            continue
        for segment, m in [
            ("one_pair", a.pairs == 1),
            ("one_way_multi_dir", (a.ways == 1) & (a.pairs > 1)),
            ("2-3", a.ways.between(2, 3)),
            ("4-5", a.ways.between(4, 5)),
            ("6-10", a.ways.between(6, 10)),
            ("11+", a.ways >= 11),
        ]:
            sel = m.to_numpy()
            if not sel.any():
                continue
            jj = a.any_jam.to_numpy()[sel]
            for k in ["reg_score", "reg_now", "final_index"]:
                right = yt[sel] == classes(a[k].to_numpy()[sel])
                rate = a[k + "_right"].to_numpy()[sel]
                if segment == "one_pair":
                    require(
                        np.array_equal(right.astype(float), rate),
                        "Nhóm một cặp cho kết quả bất nhất",
                    )
                roads.append(
                    dict(
                        **meta,
                        group=segment,
                        model=k,
                        n=int(sel.sum()),
                        pairs=int(a.pairs.to_numpy()[sel].sum()),
                        any_jam=int(jj.sum()),
                        hidden=int((jj & (yt[sel] < 3)).sum()),
                        road_ok=int(right.sum()),
                        pair_rate_sum=float(rate.sum()),
                    )
                )


def summarize(df, by):
    fields = ["n", "correct", "severe", "extreme", "actual", "reported", "hit", "ae", "se"]
    a = df.groupby(by, as_index=False)[fields].sum(min_count=1)
    den = a.n.replace(0, np.nan)
    a["accuracy_pct"] = 100 * a.correct / den
    a["recall_pct"] = 100 * a.hit / a.actual.replace(0, np.nan)
    a["precision_pct"] = 100 * a.hit / a.reported.replace(0, np.nan)
    a["mae"] = a.ae / den
    a["rmse"] = np.sqrt(a.se / den)
    a["net_needed_80"] = ((4 * a.n + 4) // 5 - a.correct).clip(lower=0)
    return a


def alerts_summary(events, keys):
    t = events.groupby(keys, as_index=False)[["n", "actual", "reported", "hit"]].sum()
    t["miss"] = t.actual - t.hit
    t["false"] = t.reported - t.hit
    t["precision_pct"] = 100 * t.hit / t.reported.replace(0, np.nan)
    t["recall_pct"] = 100 * t.hit / t.actual.replace(0, np.nan)
    t["f1"] = 2 * t.hit / (t.reported + t.actual).replace(0, np.nan)
    return t


def road_summary(roads):
    t = roads.groupby(["group", "model"], as_index=False)[
        ["n", "pairs", "any_jam", "hidden", "road_ok", "pair_rate_sum"]
    ].sum()
    t["accuracy_road_pct"] = 100 * t.road_ok / t.n
    t["accuracy_pair_equal_weight_pct"] = 100 * t.pair_rate_sum / t.n
    t["hidden_pct_if_any_jam"] = 100 * t.hidden / t.any_jam.replace(0, np.nan)
    return t


def levels_report(matrices):
    counts = matrices.groupby(["scope", "h", "model", "actual", "pred"], as_index=False).n.sum()
    counts["actual_name"] = counts.actual.map(dict(enumerate(NAMES)))
    counts["pred_name"] = counts.pred.map(dict(enumerate(NAMES)))
    counts["pct_of_actual"] = (
        100
        * counts.n
        / counts.groupby(["scope", "h", "model", "actual"]).n.transform("sum").replace(0, np.nan)
    )
    items = []
    for (scope, h, k), u in counts.groupby(["scope", "h", "model"]):
        a = (
            u.pivot(index="actual", columns="pred", values="n")
            .reindex(index=range(4), columns=range(4))
            .to_numpy()
        )
        for i, name in enumerate(NAMES):
            n = int(a[i].sum())
            out = int(a[:, i].sum())
            hit = int(a[i, i])
            items.append(
                dict(
                    scope=scope,
                    h=h,
                    model=k,
                    level=name,
                    n=n,
                    reported=out,
                    correct=hit,
                    precision_pct=100 * hit / out if out else np.nan,
                    recall_pct=100 * hit / n if n else np.nan,
                    f1_pct=200 * hit / (n + out) if n + out else np.nan,
                )
            )
    for k in ["final_index", "final_class"]:
        agg = (
            counts[(counts.scope == "all") & (counts.model == k)]
            .groupby(["actual", "pred"])
            .n.sum()
            .unstack()
        )
        agg.index, agg.columns = NAMES, NAMES
        print(k, "· gộp ba tầm · hàng là thực tế, cột là dự báo · % trong mỗi hàng")
        print((100 * agg.div(agg.sum(axis=1).replace(0, np.nan), axis=0)).round(2))
        off = agg.copy()
        for label in NAMES:
            off.loc[label, label] = 0
        if off.to_numpy().sum():
            i, j = np.unravel_index(off.to_numpy().argmax(), off.shape)
            print(
                "Lỗi nhiều nhất theo số lượt · thực tế",
                NAMES[i],
                "→ dự báo",
                NAMES[j],
                f"({off.iloc[i, j]:,} lượt)",
            )
    return counts, pd.DataFrame(items)


def evaluate(run, first, last, tag):
    loc = run.out / tag
    loc.mkdir(exist_ok=True)
    eval_days = dates(first, last)
    expected_keys = {(str(d), h) for d in eval_days for h in H}
    print("Các ngày chấm", ", ".join(d.strftime("%d/%m") for d in eval_days))
    src = Days(run.root, dates(VALID, last), History.keys(run.store / "profile.npz"))
    prof = LevelHistory.load(run.store / "profile.npz", src.keys)
    win = Window(src)
    for d in dates(VALID, TEST - DAY):
        win.append(d, src.grid(d))
    links = past_links(src, win, TEST)
    if first > TEST:
        for d in dates(TEST, first - DAY):
            win.append(d, src.grid(d))
    created = pd.Timestamp.now(tz="UTC").floor("us")
    models = {}
    for h in H:
        for task in TASKS:
            path = run.store / f"h{h}_{task}.txt"
            require(checksum(path) == run.settings[h][task]["digest"], "Tệp mô hình đã thay đổi")
            tree = lgb.Booster(model_file=str(path))
            require(tree.feature_name() == run.cols, "Sai đặc trưng")
            models[h, task] = tree
    rows, mats, events, roads, audit, files_saved, groups = [], [], [], [], [], [], []
    shared_rows = []
    for d in eval_days:
        f, r, s = src.load(d)
        grid = np.full(src.n * 96, np.nan, "f")
        grid[96 * r + s] = f.congestion.to_numpy("f")
        win.append(d, grid)
        nex = src.grid(d + DAY) if d < last else win.empty
        common_origin = np.logical_and.reduce([checked_labels(f, r, s, k, grid, nex)[1] for k in H])
        base = extend_base(d, f, r, s, grid, win, links)
        cur = prof.at(d, r, s, 0)
        for h in H:
            rec = dict(date=str(d), h=h)
            target, keep, stats = checked_labels(f, r, s, h, grid, nex)
            # Đích ở đúng 00:00 ngày sự cố cũng phải bỏ, kể cả khi Gold có sẵn nhãn.
            omit = (s + h // 15 >= 96) & (d + DAY in BAD)
            require(
                not keep[omit].any() and not np.isfinite(target[omit]).any(),
                "Còn nhãn thuộc ngày sự cố",
            )
            stats["excluded_target_slots"] = int(omit.sum())
            stats["forecast_rows"] = int((~omit).sum())
            ix = np.flatnonzero(keep)
            require(ix.size > 0, f"{d} thiếu toàn bộ nhãn đã kiểm tra của {h} phút")
            audit.append(dict(**rec, **stats, n=len(f), slots=f.ts_15min.nunique()))
            v = make_features(d, r, s, h, base, win, prof, cur)
            require(list(v) == run.cols, "Thứ tự cột học và đánh giá khác nhau")
            prob = np.empty((len(ix), 4), "d")
            score = np.empty(len(f), "d")
            now = np.empty(len(f), "d")
            for j in range(0, len(f), 70000):
                cut = slice(j, j + 70000)
                a = matrix(v, np.arange(j, min(len(f), j + 70000)))
                score[cut] = predict_booster(run, models[h, "score"], a, "score")
                now[cut] = predict_booster(run, models[h, "now"], a, "now")
                lo, hi = np.searchsorted(ix, [j, j + 70000])
                if hi > lo:
                    prob[lo:hi] = predict_booster(
                        run, models[h, "level"], a[ix[lo:hi] - j], "level"
                    )
                del a
            w = run.settings[h]["weight_score"]
            forecast = np.clip(w * score + (1 - w) * now, 0, 1)
            require(np.isfinite(forecast).all() and np.isfinite(prob).all(), "Kết quả bị thiếu")
            if SAVE_PREDICTIONS:
                if omit.any():
                    files_saved.append(
                        save_forecast(
                            run,
                            f.loc[~omit].reset_index(drop=True),
                            d,
                            h,
                            forecast[~omit],
                            loc,
                            created,
                        )
                    )
                else:
                    files_saved.append(save_forecast(run, f, d, h, forecast, loc, created))
            x = f.congestion.to_numpy("d")[ix]
            peak = base["peak"][ix].astype(bool)
            y = target[ix]
            yt = classes(y)
            sc = dict(
                persistence=x,
                history=v["hist"][ix].astype("d"),
                reg_score=score[ix],
                reg_now=now[ix],
                final_index=forecast[ix],
            )
            del v
            pred = {k: classes(p) for k, p in sc.items()}
            cfg = run.settings[h]["level"]
            pred.update(final_class=choice(prob, 0), final_guard=choice(prob, cfg["penalty"]))
            same = common_origin[ix]
            for scp, take_common in [("all", same), ("peak", same & peak)]:
                for m, cl in pred.items():
                    er = sc[m][take_common] - y[take_common] if m in sc else None
                    shared_rows.append(
                        dict(
                            **rec,
                            scope=scp,
                            model=m,
                            **row_score(table(yt[take_common], cl[take_common]), er),
                        )
                    )
            road_eval(f, ix, y, sc, peak, rec, rows, roads)
            quality = base["share_tomtom_derived"][ix]
            for grp, mask in [
                ("derived", quality > 0),
                ("no_derived", quality == 0),
                ("unknown", ~np.isfinite(quality)),
            ]:
                if not mask.any():
                    continue
                for k in ["persistence", "history", "final_index", "final_class"]:
                    matrix_q = table(yt[mask], pred[k][mask])
                    groups.append(
                        dict(
                            **rec,
                            source_group=grp,
                            model=k,
                            **row_score(matrix_q, sc[k][mask] - y[mask] if k in sc else None),
                        )
                    )
            for scope, take in [("all", np.ones(len(y), bool)), ("peak", peak)]:
                meta_key = dict(**rec, scope=scope)
                for k, z in pred.items():
                    mat = table(yt[take], z[take])
                    rows.append(
                        dict(
                            **meta_key,
                            unit="segment",
                            model=k,
                            **row_score(mat, sc[k][take] - y[take] if k in sc else None),
                        )
                    )
                    mats.extend(confusion_rows(meta_key, k, mat))
                for state, cond in [("clear_now", x < 0.6), ("jam_now", x >= 0.6)]:
                    use = take & cond
                    truth = yt == 3
                    signals = dict(
                        final_index=pred["final_index"] == 3,
                        final_class=pred["final_class"] == 3,
                        final_guard=pred["final_guard"] == 3,
                        final_alert=prob[:, 3] >= cfg["alerts"][state]["threshold"],
                    )
                    for k, signal in signals.items():
                        events.append(
                            dict(
                                **meta_key,
                                at_origin=state,
                                model=k,
                                n=int(use.sum()),
                                actual=int((truth & use).sum()),
                                reported=int((signal & use).sum()),
                                hit=int((signal & truth & use).sum()),
                            )
                        )
        print(d, "· đủ 3 tầm", flush=True)
        del base, cur, grid, f
        gc.collect()
    daily, matrices, alarm, roads, labels = [
        pd.DataFrame(x) for x in [rows, mats, events, roads, audit]
    ]
    require(
        len(labels) == len(expected_keys)
        and set(zip(labels.date, labels.h)) == expected_keys
        and labels.verified.min() > 0,
        "Thiếu tầm hoặc ngày",
    )
    require(
        (daily.groupby(["unit", "date", "h", "scope"]).n.nunique() == 1).all(),
        "Các cách dự đoán lệch mẫu",
    )
    require(
        (
            matrices.groupby(["date", "h", "scope", "model", "actual"])
            .n.sum()
            .unstack("model")
            .nunique(axis=1)
            == 1
        ).all(),
        "Nhãn giữa các mô hình khác nhau",
    )
    pooled = summarize(daily, ["unit", "scope", "model"])
    metrics = summarize(daily, ["unit", "scope", "h", "model"])
    gaps = metrics.query('unit=="segment"').pivot(
        index=["scope", "h"], columns="model", values="mae"
    )
    gaps["best_baseline"] = gaps[["history", "persistence"]].min(axis=1)
    gaps["gain_pct"] = 100 * (1 - gaps.final_index / gaps.best_baseline.replace(0, np.nan))
    gaps["wins_both"] = gaps.final_index < gaps.best_baseline
    if labels.disagree.sum() > 0:
        print("Chú ý. Số nhãn khác với chỉ số đúng mốc và đã bị loại", int(labels.disagree.sum()))
    print(
        "Số lượt theo tầm. missing gồm nhãn trống và các ô đã che đích 10/12. excluded_target_slots là số ô bị loại do đích. verified là số lượt thực sự chấm."
    )
    print(
        labels.groupby("h")[
            [
                "n",
                "raw",
                "missing",
                "excluded_target_slots",
                "no_clean_target",
                "disagree",
                "verified",
            ]
        ].sum()
    )
    print("Mức giảm MAE so với mốc tốt hơn. Số dương là cải thiện.")
    print(gaps[["history", "persistence", "final_index", "gain_pct", "wins_both"]].round(6))
    print("Kết quả gộp cả ngày ·", tag)
    for unit, k, title in [
        ("segment", "final_class", "Đoạn và chiều · bộ phân loại"),
        ("segment", "final_index", "Đoạn và chiều · phân mức chỉ số"),
        ("road", "final_index", "Tên đường · phân mức sau khi lấy trung bình"),
    ]:
        rec = pooled.loc[
            (pooled.unit == unit) & (pooled.model == k) & (pooled.scope == "all")
        ].iloc[0]
        if rec.n > 0:
            mark = (
                "đạt mốc 80%"
                if 5 * rec.correct >= 4 * rec.n
                else f"còn thiếu {int(rec.net_needed_80):,} lượt đúng để đạt 80%"
            )
            print(f"{title} · {rec.accuracy_pct:.3f}% · {mark}")
    print("Bảng chi tiết. Ô MAE và RMSE trống với bộ chỉ trả ra lớp.")
    print(
        pooled.query('scope=="all"')[
            [
                "unit",
                "model",
                "n",
                "accuracy_pct",
                "mae",
                "rmse",
                "severe",
                "recall_pct",
                "precision_pct",
            ]
        ].round(5)
    )
    print("Tỷ lệ đúng bốn mức (%) từng đoạn và chiều")
    print(
        metrics.query('unit=="segment"')
        .pivot(index=["scope", "h"], columns="model", values="accuracy_pct")
        .round(3)
    )
    headline = metrics.query("model in ['persistence','history','final_index']").copy()
    headline["granularity"] = headline.unit.map({"road": "duong", "segment": "doan"})
    headline["model"] = headline.model.replace(
        {"persistence": "giu_nguyen_hien_tai", "history": "trung_binh_lich_su"}
    )
    headline["scope"] = headline.scope.replace({"all": "cả ngày", "peak": "giờ cao điểm"})
    headline["horizon_min"] = headline.h
    for k, c in [
        ("trung_dung_muc", "accuracy_pct"),
        ("bat_duoc_ca_tac", "recall_pct"),
        ("bao_tac_la_dung", "precision_pct"),
    ]:
        headline[k] = headline[c] / 100
    headline["eval_start"] = first
    headline["eval_end"] = last
    headline["created_at"] = created
    headline = headline[
        [
            "granularity",
            "model",
            "horizon_min",
            "scope",
            "n",
            "mae",
            "rmse",
            "trung_dung_muc",
            "bat_duoc_ca_tac",
            "bao_tac_la_dung",
            "eval_start",
            "eval_end",
            "created_at",
        ]
    ]
    require(
        len(headline) == 36
        and not headline.duplicated(["granularity", "model", "horizon_min", "scope"]).any(),
        "Bảng chấm thiếu hoặc trùng",
    )
    headline.to_parquet(loc / "evaluation.parquet", index=False)
    tables = dict(
        pooled=pooled,
        by_horizon=metrics,
        daily=daily,
        matrices=matrices,
        alerts_daily=alarm,
        alerts=alerts_summary(alarm, ["scope", "h", "at_origin", "model"]),
        alert_all=alerts_summary(alarm, ["scope", "at_origin", "model"]),
        road_groups=road_summary(roads),
        road_groups_daily=roads,
        labels_verified=labels,
        evaluation=headline,
        mae_gains=gaps.reset_index(),
    )
    tables["quality_groups"] = summarize(pd.DataFrame(groups), ["source_group", "h", "model"])
    tables["quality_groups_daily"] = pd.DataFrame(groups)
    tables["confusions"], tables["per_class"] = levels_report(matrices)
    tables["importance"] = pd.DataFrame(
        [
            dict(h=h, task=task, feature=feat, gain=float(gain))
            for (h, task), tree in models.items()
            for feat, gain in zip(run.cols, tree.feature_importance(importance_type="gain"))
        ]
    )
    tables["eval_days"] = pd.DataFrame({"date": list(map(str, eval_days))})
    tables["excluded_days"] = pd.DataFrame(
        [
            {
                "date": str(INCIDENT),
                "timezone": TZ,
                "reason": EXCLUSION_REASON,
                "applies_to": "origin,target,history",
            }
        ]
    )
    if SAVE_PREDICTIONS:
        require(
            len(files_saved) == len(expected_keys)
            and {(u["date"], u["h"]): u["n"] for u in files_saved}
            == labels.set_index(["date", "h"])["forecast_rows"].to_dict(),
            "Tệp dự báo chưa đủ",
        )
        tables["prediction_files"] = pd.DataFrame(files_saved)
    write_json(
        loc / "complete.json",
        dict(
            first=first,
            last=last,
            model=run.signature,
            predictions=files_saved,
            eval_version=run.eval_version,
            used=eval_days,
            exclusion=EXCLUSION_REASON,
        ),
    )
    tables["common_origins_daily"] = pd.DataFrame(shared_rows)
    same = summarize(tables["common_origins_daily"], ["scope", "h", "model"])
    require(
        same.groupby("scope").n.nunique().eq(1).all() and same.query('scope=="all"').n.min() > 0,
        "Mẫu chung ba tầm không đồng nhất",
    )
    tables["common_origins"] = same
    print("Cùng các mốc xuất phát có đủ ba nhãn · kết quả bổ sung")
    print(
        same.query("scope=='all' and model in ['final_class','final_index']")[
            ["h", "model", "n", "accuracy_pct", "mae", "recall_pct", "precision_pct"]
        ].round(5)
    )
    return tables


def export(run, tables, filename, metadata):
    path = run.out / filename
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for k, v in tables.items():
            if not v.empty:
                z.writestr(k + ".csv", v.to_csv(index=False))
        z.writestr(
            "settings.json",
            json.dumps(
                dict(
                    version=run.eval_version,
                    model_version=REV,
                    settings=run.settings,
                    source=metadata,
                    dates=tables["eval_days"].date.tolist(),
                    exclusion=EXCLUSION_REASON,
                ),
                indent=2,
                ensure_ascii=False,
                default=str,
            ),
        )
        z.writestr(
            "readme.txt",
            """TV1 · all gồm cả peak. Điểm tính theo số lượt. segment là mã đoạn × chiều, road gộp các chỉ số cùng tên và thời điểm. Không cộng các mô hình với nhau.
final_index là dự báo 0–1 dành cho dashboard. final_class chọn xác suất cao nhất. final_guard giảm lỗi lệch từ hai mức. final_alert dùng ngưỡng cảnh báo riêng. Mức 0 Thoáng, 1 Đông, 2 Ùn, 3 Tắc. Ma trận xếp theo mức thực tế, sau đó mức dự báo. severe là số lượt lệch ít nhất hai mức.
common_origins chỉ giữ cùng các mốc xuất phát đủ cả ba nhãn. Điểm chính vẫn chấm riêng từng tầm. Ngày 10/12/2026 bị loại vì sự cố API theo xác nhận của nhóm. Xem eval_days.csv để biết chính xác ngày chấm. Loại cả đích 10/12 từ tối 09/12 và lịch sử tham chiếu tới 10/12. any_jam, hidden đo tắc cục bộ bị che khi gộp.
confusions là tỷ lệ theo từng hàng thực tế. quality_groups chia theo việc đầu vào hiện tại có ô 5 phút suy TomTom, không khẳng định lỗi trọng số. Nếu thiếu cột, nhóm là unknown.
Lưu ý Gold có thể ước lượng tham số trên toàn bộ lịch sử. Tầm là khoảng cách giữa hai ô đã quan sát, chưa đo thời gian báo trước thực trên hệ thống live.""",
        )
    with zipfile.ZipFile(path) as z:
        require(z.testzip() is None, "Không đọc được tệp ZIP sau khi ghi")
    print("Đã lưu", path)

    return path


def verify(run):
    require_complete_period(run)
    restore(run)
    meta = run.snapshot
    run.out.mkdir(parents=True, exist_ok=False)
    first, last = date(2026, 12, 16), date(2026, 12, 22)
    client = login()
    path2, meta2 = read_gold(run, client, first, last, "followup", 2_000_000_000)
    require(
        meta["meta"]["fields"] == meta2["meta"]["fields"],
        "Cột đầu vào khác bản đã học. Cần đối chiếu Gold trước khi chấm.",
    )
    info2 = split_file(path2, run.root, first, last)
    slots2, days2 = clean_audit(path2)
    require(
        set(pd.to_datetime(days2.date).dt.date) == set(dates(first, last))
        and all(
            q.slot.max() >= "23:00" and q.slot.min() < "02:00" for _, q in slots2.groupby("date")
        ),
        "Chưa đủ tuần hoặc trống đầu/cuối ngày. Kiểm tra đồng bộ Gold.",
    )
    print(days2[["date", "n", "zero_pct", "mean_congestion"]].round(4))

    extra = evaluate(run, first, last, "16_22")
    extra.update(quality_by_slot=slots2, quality_by_day=days2)
    report2 = export(
        run,
        extra,
        "tv1_final_16_22.zip",
        dict(
            train_snapshot=meta,
            evaluation_snapshot=meta2,
            checks=info2,
            model_signature=run.signature,
        ),
    )

    return report2


def main(argv=None):
    arg = parser("Đánh giá bộ mô hình có sẵn trên 16–22/12/2026, không huấn luyện")
    args = arg.parse_args(argv)
    with session(args, "16_22") as run:
        return verify(run)


if __name__ == "__main__":
    main()
