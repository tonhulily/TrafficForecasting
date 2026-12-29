"""Huấn luyện 9 mô hình và chọn trọng số trước kỳ kiểm tra sáu ngày."""

import gc
import hashlib
import json
import shutil
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np

from .config import (
    BEGIN,
    DAY,
    FEATURES,
    LEAVES,
    REG_ROUNDS,
    RELEASE,
    ROUNDS,
    TASKS,
    TEST,
    THREADS,
    VALID,
    H,
    parser,
    require,
    session,
)
from .extract import split_verified, training_sources
from .features import build, samples
from .models import base_score, choice, predict_booster
from .storage import checksum, write_json


def threshold_on_validation(y, score):
    # Khảo sát trên tập 19–22/12. Mặc định cần >=100 dự báo để xét mục tiêu precision 60%.
    cuts = np.arange(1, 100) / 100
    idx = np.argsort(score)
    k = np.searchsorted(score[idx], cuts)
    pos = np.r_[0, np.cumsum(y[idx])]
    hits = pos[-1] - pos[k]
    pred = len(score) - k
    precision = hits / np.maximum(pred, 1)
    recall = hits / max(1, pos[-1])
    f1 = 2 * hits / np.maximum(1, pos[-1] + pred)
    feasible = (precision >= 0.60) & (pred >= 100)
    if pos[-1] == 0 or not len(y):
        return dict(threshold=0.5, mode="no_positive", val_n=len(y), val_positives=0)
    j = int(np.argmax(np.where(feasible, f1, -1))) if feasible.any() else int(np.argmax(f1))
    return dict(
        threshold=float(cuts[j]),
        mode="precision60" if feasible.any() else "fallback_f1",
        val_n=int(len(y)),
        val_positives=int(pos[-1]),
        val_predictions=int(pred[j]),
        val_precision=float(precision[j]),
        val_recall=float(recall[j]),
        val_f1=float(f1[j]),
    )


def make_ds(run, x, ys, task, ref=None):
    target = ys[:, 1].copy() if task == "level" else ys[:, 0] - base_score(run, x, task)
    return lgb.Dataset(
        x,
        label=target,
        reference=ref,
        feature_name=run.cols,
        categorical_feature=["weekday", "highway"],
    )


def params(h, task):
    p = dict(
        learning_rate=0.085,
        num_leaves=LEAVES,
        min_data_in_leaf=100,
        max_bin=127,
        feature_fraction=0.90,
        bagging_fraction=0.9,
        bagging_freq=1,
        lambda_l2=3.0,
        seed=2026 + h,
        deterministic=True,
        force_col_wise=True,
        num_threads=THREADS,
        verbosity=-1,
    )
    if task == "level":
        p.update(objective="multiclass", num_class=4, metric="multi_logloss")
    else:
        p.update(objective="regression_l1", metric="l1", learning_rate=0.075)
    if task == "now":
        p.update(seed=3050 + h, learning_rate=0.065, lambda_l2=1.5)
    return p


def policy(y, p):
    trials = []
    for penalty in [0.0, 0.025, 0.05, 0.1, 0.2, 0.35, 0.5, 0.75, 1.0]:
        z = choice(p, penalty)
        trials.append(
            dict(
                penalty=penalty,
                accuracy=float((y == z).mean()),
                severe=float((abs(y - z) >= 2).mean()),
                recall=float(((z == 3) & (y == 3)).sum() / max(1, (y == 3).sum())),
            )
        )
    # Chọn riêng phương án hạn chế lỗi nặng, luôn giữ đối chứng argmax.
    a = trials[0]
    eligible = [
        u
        for u in trials
        if u["accuracy"] >= a["accuracy"] - 0.0015 and u["recall"] >= a["recall"] - 0.01
    ]
    return min(eligible, key=lambda k: (k["severe"], -k["accuracy"], k["penalty"]))[
        "penalty"
    ], trials


def fit_once(run, h, task):
    model_file = run.store / f"h{h}_{task}.txt"
    info_file = model_file.with_suffix(".json")
    vp = run.store / f"val_{h}_{task}.npy"
    if info_file.is_file() and model_file.is_file() and (task == "level" or vp.is_file()):
        info = json.loads(info_file.read_text())
        if (
            info["signature"] == run.signature
            and info["features"] == run.cols
            and info["params"] == params(h, task)
            and info["digest"] == checksum(model_file)
            and (task == "level" or info.get("val_digest") == checksum(vp))
        ):
            print("Đã có mô hình", h, task, "· dùng lại", flush=True)
            return info
    p = params(h, task)
    x, y = samples(run.samples, h, ["fit"])
    xv, yv = samples(run.samples, h, ["stop"])
    require(set(np.unique(y[:, 1])) == set(range(4)), "Thiếu một trong bốn mức khi học")
    ds = make_ds(run, x, y, task)
    val = make_ds(run, xv, yv, task, ds)
    print(h, task, "· chọn số vòng ·", len(y), "mẫu", flush=True)
    rounds = ROUNDS if task == "level" else REG_ROUNDS
    model = lgb.train(
        p,
        ds,
        num_boost_round=rounds,
        valid_sets=[val],
        callbacks=[lgb.early_stopping(35, verbose=False), lgb.log_evaluation(100)],
    )
    steps = int(model.best_iteration or rounds)
    del ds, val, x, y, xv, yv
    gc.collect()
    xb, yb = samples(run.samples, h, ["blend"])
    pb = predict_booster(run, model, xb, task)
    info = dict(h=h, task=task, params=p, signature=run.signature, rounds=steps, features=run.cols)
    if task == "level":
        yb = yb[:, 1].astype(int)
        info["penalty"], info["policy_grid"] = policy(yb, pb)
        cur = xb[:, run.cols.index("now")]
        info["alerts"] = {
            name: threshold_on_validation(yb[ix] == 3, pb[ix, 3])
            for name, ix in [("clear_now", cur < 0.6), ("jam_now", cur >= 0.6)]
        }
        a = pb.argmax(1) == yb
        info["validation_accuracy"] = float(a.mean())
        # Đo độ nhạy của mô hình khi ẩn sáu cột về liên hệ giữa các đoạn.
        use = xb[:, run.cols.index("link_n")] > 0
        for k, c in enumerate(run.cols):
            if c.startswith("link_"):
                xb[:, k] = 0.0 if c in ["link_n", "link_strength"] else np.nan
        no_link = predict_booster(run, model, xb, task).argmax(1) == yb
        info["mask_links"] = dict(
            n=int(use.sum()), correct=int(a[use].sum()), masked_correct=int(no_link[use].sum())
        )
    else:
        np.save(vp, np.column_stack([yb[:, 0], pb]), allow_pickle=False)
        info["val_digest"] = checksum(vp)
        info["validation_mae"] = float(abs(pb - yb[:, 0]).mean())
    del xb, yb, pb, model
    gc.collect()
    xf, yf = samples(run.samples, h, ["fit", "extra"])
    info["n_refit"] = len(yf)
    print(h, task, "· học lại", len(yf), "mẫu ·", steps, "vòng", flush=True)
    final = lgb.train(
        p, make_ds(run, xf, yf, task), num_boost_round=steps, callbacks=[lgb.log_evaluation(100)]
    )
    tmp = run.cache / model_file.name
    final.save_model(str(tmp))
    info["digest"] = checksum(tmp)
    part_file = model_file.with_suffix(".txt.part")
    shutil.copyfile(tmp, part_file)
    require(checksum(part_file) == info["digest"], "Tệp lưu tạm chưa đủ")
    part_file.replace(model_file)
    require(
        checksum(model_file) == info["digest"],
        "Drive ghi mô hình chưa đủ. Kiểm tra ổ đĩa trước khi chạy lại.",
    )
    js = run.cache / info_file.name
    js.write_text(json.dumps(info, indent=2))
    partial = info_file.with_suffix(".json.partial")
    shutil.copyfile(js, partial)
    partial.replace(info_file)
    return info


def ready(run):
    try:
        if not (run.store / "profile.npz").is_file():
            return False
        saved = json.loads((run.store / "finished.json").read_text())
        return (
            saved["signature"] == run.signature
            and checksum(run.store / "profile.npz") == saved["history"]
            and all(
                (run.store / f"h{h}_{task}.json").is_file()
                and checksum(run.store / f"h{h}_{task}.txt")
                == saved["models"][str(h)][task]["digest"]
                and saved["models"][str(h)][task]["params"] == params(h, task)
                for h in H
                for task in TASKS
            )
        )
    except (FileNotFoundError, KeyError, ValueError):
        return False


def refit(run):
    require(
        not (run.store / "finished.json").exists(),
        "Hãy kiểm tra thư mục thí nghiệm trước khi chạy lại.",
    )
    run.cols = build(run.root, run.out, run.samples)
    require(
        run.cols == FEATURES and len(run.cols) == len(set(run.cols)) == 80, "Cột học không khớp"
    )
    shutil.copyfile(run.out / "history.npz", run.store / "profile.npz")
    shutil.copyfile(run.out / "labels_train.csv", run.store / "labels_train.csv")
    run.settings = {}
    for h in H:
        run.settings[h] = {}
        for task in TASKS:
            start = time.monotonic()
            run.settings[h][task] = fit_once(run, h, task)
            print(
                f"Đã lưu {h} phút · {task} · {(time.monotonic() - start) / 60:.1f} phút", flush=True
            )
            gc.collect()
        va, vb = [
            np.load(run.store / f"val_{h}_{task}.npy", allow_pickle=False)
            for task in ["score", "now"]
        ]
        require(np.array_equal(va[:, 0], vb[:, 0]), "Hai tập chọn trọng số khác nhau")
        trials = []
        for i in range(21):
            w = i / 20
            er = w * va[:, 1] + (1 - w) * vb[:, 1] - va[:, 0]
            trials.append([float(abs(er).mean()), float(np.sqrt((er**2).mean())), w])
        loss, rmse, w = min(trials)
        run.settings[h]["weight_score"] = w
        run.settings[h]["selection_mae"] = loss
        run.settings[h]["selection_rmse"] = rmse
        print(
            h,
            "phút · tỷ trọng hồi quy theo lịch sử và hiện tại",
            w,
            "· MAE chọn phối hợp",
            round(loss, 6),
            flush=True,
        )
    saved = dict(
        signature=run.signature,
        cols=run.cols,
        models=run.settings,
        history=checksum(run.store / "profile.npz"),
    )
    write_json(run.store / "finished.json", saved)


def train(run, from_gold=False):
    """Tái huấn luyện có checkpoint, luôn tách khỏi thư mục đã công bố."""
    require(lgb.__version__ == "4.6.0", "Cần LightGBM 4.6.0")
    sources = training_sources(run, from_gold)
    code = Path(__file__).parent
    identity = dict(
        source=[s["sha256"] for _, s in sources],
        from_gold=from_gold,
        lgb=lgb.__version__,
        threads=THREADS,
        code={
            k: checksum(code / k)
            for k in ["config.py", "features.py", "models.py", "train.py", "extract.py"]
        },
    )
    run.signature = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    run.store = run.work / "retrain_final22" / run.signature[:16] / "models"
    require(
        run.home.resolve() not in run.store.resolve().parents
        and (run.work / RELEASE).resolve() not in run.store.resolve().parents,
        "Trùng thư mục đã chốt",
    )
    run.store.mkdir(exist_ok=True, parents=True)
    if ready(run):
        print("Đã có đủ 9 mô hình. Dùng lại", run.store)
        return run.store
    require(
        not (run.store / "finished.json").exists(), "Bản học lại không toàn vẹn. Kiểm tra thư mục."
    )
    print("Thư mục học lại", run.store)
    split_verified(run, sources[0], BEGIN, VALID - DAY)
    split_verified(run, sources[1], VALID, TEST - DAY)
    write_json(
        run.store / "sources.json",
        dict(
            from_gold=from_gold,
            signature=run.signature,
            sources=[s for _, s in sources],
            identity=identity,
        ),
    )
    refit(run)
    require(ready(run), "Thiếu mô hình hoặc hồ sơ sau khi học lại")
    print("Đã tạo đủ 9 mô hình. Đánh giá với --model-dir", run.store)
    return run.store


def main(argv=None):
    arg = parser("Huấn luyện Final_22 trong thư mục riêng")
    arg.add_argument(
        "--from-gold",
        action="store_true",
        help="Đọc hoặc dùng cache Gold thay cho hai snapshot đã chốt",
    )
    args = arg.parse_args(argv)
    with session(args.work) as run:
        train(run, args.from_gold)


if __name__ == "__main__":
    main()
