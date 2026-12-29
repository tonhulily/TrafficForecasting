"""Đọc bộ mô hình đã chốt, kiểm tra lịch sử và suy luận bằng LightGBM."""

import hashlib
import json

import lightgbm as lgb
import numpy as np

from .config import CUT, FEATURES, MODEL_HASH, SIG, TASKS, THREADS, H, require
from .features import matrix
from .storage import checksum


def classes(y):
    return np.searchsorted(CUT, np.asarray(y, dtype="d"), side="right")


def base_score(run, x, task):
    if task == "now":
        return x[:, run.cols.index("now")].astype("d")
    return (
        x[:, run.cols.index("hist")].astype("d") + x[:, run.cols.index("now")].astype("d")
    ) * 0.5


DIST = np.abs(np.arange(4)[:, None] - np.arange(4))


def choice(p, penalty):
    # Tối thiểu hóa P(sai) + lambda * P(sai từ hai mức).
    if penalty == 0:
        return p.argmax(axis=1)
    far = np.column_stack([p[:, 2] + p[:, 3], p[:, 3], p[:, 0], p[:, 0] + p[:, 1]])
    return (p - penalty * far).argmax(axis=1)


def predict_booster(run, model, x, task):
    y = model.predict(x, num_threads=THREADS)
    if task == "level":
        require(
            y.shape == (len(x), 4) and np.isfinite(y).all() and np.allclose(y.sum(1), 1.0),
            "Xác suất lỗi",
        )
        return y
    return np.clip(base_score(run, x, task) + y, 0.0, 1.0)


def restore(run, model_dir=None):
    """Mặc định chỉ nhận đúng mô hình công bố. Bản huấn luyện lại mang mã riêng."""
    require(lgb.__version__ == "4.6.0", "Cần LightGBM 4.6.0")
    if model_dir is not None:
        run.store = model_dir.expanduser().resolve()
    saved = json.loads((run.store / "finished.json").read_text(encoding="utf-8"))
    digest = hashlib.sha256(json.dumps(saved["models"], sort_keys=True).encode()).hexdigest()
    if model_dir is None:
        require(
            saved["signature"] == SIG and digest == MODEL_HASH,
            "Bộ mô hình, trọng số hoặc ngưỡng khác Final_22",
        )
    else:
        info = json.loads((run.store / "sources.json").read_text(encoding="utf-8"))
        require(info["signature"] == saved["signature"] != SIG, "Bản học lại phải có mã riêng")
        run.signature = saved["signature"]
        run.eval_version = "tv1_retrain22"
    run.cols = saved["cols"]
    require(run.cols == FEATURES and len(set(run.cols)) == 80, "Sai 80 đặc trưng hoặc thứ tự cột")
    require(checksum(run.store / "profile.npz") == saved["history"], "Sai hồ sơ lịch sử")
    run.settings = {int(h): v for h, v in saved["models"].items()}
    for h in H:
        require(0 <= run.settings[h]["weight_score"] <= 1, "Trọng số ngoài miền")
        for task in TASKS:
            info = run.settings[h][task]
            require(
                info["signature"] == run.signature
                and info["features"] == run.cols
                and checksum(run.store / f"h{h}_{task}.txt") == info["digest"],
                f"Mô hình h{h}_{task} không khớp",
            )
    print("Đã kiểm tra 9 mô hình, 80 đặc trưng và hồ sơ lịch sử", run.signature[:16])


def regressors(run):
    result = {}
    for h in H:
        for task in ("score", "now"):
            model = lgb.Booster(model_file=str(run.store / f"h{h}_{task}.txt"))
            require(model.feature_name() == run.cols, "Sai thứ tự đặc trưng")
            result[h, task] = model
    return result


def index_prediction(run, models, h, values):
    """Hai hồi quy dự đoán phần dư, cộng mốc tham chiếu rồi phối hợp như Colab."""
    require(list(values) == run.cols, "Thiếu hoặc sai thứ tự đặc trưng")
    w = run.settings[h]["weight_score"]
    out = np.empty(len(values["now"]), "d")
    for start in range(0, len(out), 70000):
        end = min(start + 70000, len(out))
        x = matrix(values, np.arange(start, end))
        score = predict_booster(run, models[h, "score"], x, "score")
        now = predict_booster(run, models[h, "now"], x, "now")
        out[start:end] = np.clip(w * score + (1 - w) * now, 0, 1)
    require(np.isfinite(out).all(), "Dự báo có giá trị trống")
    return out
