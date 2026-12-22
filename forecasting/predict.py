"""Lệnh dự báo trực tiếp bằng mô hình đã lưu hoặc nạp lại các kỳ đã đánh giá."""

import gc
import json

import lightgbm as lgb
import numpy as np
import pandas as pd

from .config import (
    DAY,
    END,
    LABELS,
    PERIODS,
    TEST,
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
    extend_base,
    make_features,
    matrix,
    past_links,
    split_file,
)
from .models import predict_booster, restore
from .publish import DST, prepare_local, publish
from .storage import login, save_forecast, write_json


def locate(run):
    parents = (
        [run.home / run.result] if run.result else sorted(run.home.glob(run.pattern), reverse=True)
    )
    for parent in parents:
        path = parent / run.period / "complete.json"
        if not path.is_file():
            continue
        r = json.loads(path.read_text())
        if (
            r.get("model") == run.signature
            and r.get("eval_version") == run.eval_version
            and r.get("used") == list(map(str, run.days))
        ):
            return path.parent
    raise FileNotFoundError(
        f"Chưa có bộ kết quả hoàn chỉnh {run.period} đúng phiên bản. Kiểm tra thư mục Drive hoặc chạy lệnh train hoặc evaluate tương ứng."
    )


def refresh(run):
    require_complete_period(run)
    print("Kiểm tra mô hình và lịch sử trước khi đọc Gold")
    restore(run)
    left = run.days[0] - 7 * DAY
    # Cần bảy ngày trước ngày đầu. Dữ liệu tháng 12 trước 16/12 đã ở local.
    client = login()
    data, history = read_gold(
        run, client, left, run.days[-1], "refresh_" + run.period, 3_000_000_000
    )
    require(
        history["meta"]["fields"] == [c for c in run.snapshot["meta"]["fields"] if c not in LABELS],
        "Cột đầu vào Gold đã thay đổi",
    )
    split_file(data, run.root, left, run.days[-1], evaluation=False)
    slots_new, day_check = clean_audit(data)
    require(
        len(day_check) == len(dates(left, run.days[-1]))
        and all(
            q.slot.min() < "02:00" and q.slot.max() >= "23:00" for _, q in slots_new.groupby("date")
        ),
        "Có ngày trống đầu hoặc cuối. Kiểm tra nguồn trước khi ghi.",
    )
    print(day_check[["date", "n", "zero_pct", "mean_congestion"]])
    folder = run.out / run.period
    folder.mkdir(parents=True, exist_ok=False)
    # Hồ sơ và liên hệ cố định như bước kiểm chứng. Không đọc nhãn khi dự báo mới.
    src = Days(
        run.root,
        dates(VALID, END) + dates(left, run.days[-1]),
        History.keys(run.store / "profile.npz"),
    )
    prof = LevelHistory.load(run.store / "profile.npz", src.keys)
    win = Window(src)
    for d in dates(VALID, TEST - DAY):
        win.append(d, src.grid(d))
    links = past_links(src, win, TEST)
    for d in dates(left, run.days[0] - DAY):
        win.append(d, src.grid(d))
    models = {}
    for h in H:
        for task in ["score", "now"]:
            model = lgb.Booster(model_file=str(run.store / f"h{h}_{task}.txt"))
            require(model.feature_name() == run.cols, "Thứ tự đặc trưng không khớp")
            models[h, task] = model
    created = pd.Timestamp.now(tz="UTC").floor("us")
    items = []
    for d in run.days:
        f, r, s = src.load(d, labels=False, with_quality=True)
        g = np.full(src.n * 96, np.nan, "f")
        g[r * 96 + s] = f.congestion.to_numpy("f")
        win.append(d, g)
        base = extend_base(d, f, r, s, g, win, links)
        cur = prof.at(d, r, s, 0)
        for h in H:
            v = make_features(d, r, s, h, base, win, prof, cur)
            require(list(v) == run.cols, "Thứ tự đặc trưng khác lúc học")
            p = np.empty(len(f), "d")
            w = run.settings[h]["weight_score"]
            for j in range(0, len(f), 70000):
                end = min(j + 70000, len(f))
                x = matrix(v, np.arange(j, end))
                p[j:end] = np.clip(
                    w * predict_booster(run, models[h, "score"], x, "score")
                    + (1 - w) * predict_booster(run, models[h, "now"], x, "now"),
                    0,
                    1,
                )
            items.append(save_forecast(run, f, d, h, p, folder, created))
            del p, v
        print(d, "đã lưu đủ 3 tầm")
        del f, g, cur, base
        gc.collect()
    write_json(
        folder / "complete.json",
        dict(
            first=run.days[0],
            last=run.days[-1],
            model=run.signature,
            used=run.days,
            predictions=items,
            eval_version=run.eval_version,
            source=history,
        ),
    )
    return folder


def predict(run, write_bq=False):
    folder = locate(run) if run.evaluated or run.result else refresh(run)
    print("Bộ dữ liệu đã chọn", folder)
    preview = prepare_local(run, folder)
    print("Đích", DST + ".predictions", "và " + DST + ".evaluation" if run.evaluated else "")
    print("Ngày thay thế", ", ".join(map(str, run.days)))
    if write_bq:
        publish(run, preview)
    else:
        print("Chỉ xem trước. Chưa ghi BigQuery.")
        print("Để dùng lại chính bộ này, chạy lại với --result", folder.parent.name, "--write-bq")
    return folder


def main(argv=None):
    arg = parser("Dùng lại các dự báo đã chấm hoặc dự báo ngày mới bằng mô hình đã lưu")
    arg.add_argument(
        "--period", choices=PERIODS, required=True, help="Kỳ theo ngày gốc tại Việt Nam"
    )
    arg.add_argument("--result", default="", help="Tên thư mục cha của bộ kết quả đã có trên Drive")
    arg.add_argument(
        "--write-bq",
        action="store_true",
        help="Thay dự báo của những ngày đã chọn. Mặc định chỉ xem trước.",
    )
    args = arg.parse_args(argv)
    with session(args, args.period) as run:
        return predict(run, args.write_bq)


if __name__ == "__main__":
    main()
