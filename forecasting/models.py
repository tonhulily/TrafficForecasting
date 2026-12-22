"""Đọc bộ mô hình đã chốt, kiểm tra lịch sử và suy luận bằng LightGBM."""

import hashlib
import json
import shutil

import numpy as np

from .config import CUT, END, INCIDENT, TASKS, THREADS, VALID, H, require
from .features import split_file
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


def restore(run):
    meta = run.snapshot
    settings_digest = run.settings_digest
    require(
        (run.store / "finished.json").is_file(),
        f"Thiếu hồ sơ chín mô hình. Kiểm tra Drive đã chạy bản Final và thư mục {run.store}",
    )
    saved = json.loads((run.store / "finished.json").read_text())
    require(
        saved["signature"] == run.signature
        and hashlib.sha256(json.dumps(saved["models"], sort_keys=True).encode()).hexdigest()
        == settings_digest,
        "Lần huấn luyện trên Drive không khớp kết quả đã gửi",
    )
    run.cols = saved["cols"]
    run.settings = {int(h): v for h, v in saved["models"].items()}
    require(
        (run.store / "profile.npz").is_file()
        and checksum(run.store / "profile.npz") == saved["history"],
        "Thiếu hoặc sai hồ sơ lịch sử",
    )
    for h in H:
        for task in TASKS:
            model = run.store / f"h{h}_{task}.txt"
            rec = run.settings[h][task]
            require(
                rec["features"] == run.cols
                and rec["signature"] == run.signature
                and model.is_file()
                and checksum(model) == rec["digest"],
                f"Thiếu hoặc sai mô hình {h} phút, {task}",
            )
    print("Đã xác nhận 9 mô hình, trọng số và ngưỡng.")
    source = run.data / meta["file"]
    require(
        source.is_file() and source.stat().st_size == meta["size"],
        f"Không thấy bản dữ liệu đã học. Kiểm tra {source}",
    )
    local = run.cache / "frozen.parquet"
    shutil.copyfile(source, local)
    require(checksum(local) == meta["sha256"], "Dữ liệu lịch sử sai phiên bản")
    split_file(local, run.root, VALID, END, evaluation=False)
    local.unlink()
    require(not (run.root / f"{INCIDENT}.parquet").exists(), "Còn ngày đã loại")
    print("Đã kiểm tra dữ liệu lịch sử. Sẵn sàng cập nhật.")
