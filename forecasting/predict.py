"""Dự báo bằng Final_22 đã lưu. Xem lại kỳ chính hoặc tạo ngày mới từ Gold."""

import gc
from datetime import date, datetime, time

import numpy as np
import pandas as pd

from .config import (
    DAY,
    END,
    RESULT,
    TEST,
    TRAIN_CACHES,
    VALID,
    VIETNAM,
    H,
    dates,
    parser,
    require,
    session,
)
from .extract import clean_audit, read_gold, split_verified
from .features import (
    Days,
    History,
    LevelHistory,
    Window,
    extend_base,
    lookup,
    make_features,
    past_links,
    split_file,
)
from .models import index_prediction, regressors, restore
from .storage import checksum, login, save_forecast, write_json


def forecast_days(run, days, *, scoring=False):
    """Giữ nguyên hồ sơ và liên hệ đã chốt ngày 22. Cửa sổ trễ tiến theo ngày."""
    require(days and days == dates(days[0], days[-1]) and days[0] >= TEST, "Khoảng dự báo sai")
    history = dates(VALID, TEST - DAY)
    recent = dates(days[0] - 7 * DAY, days[0] - DAY)
    profile = run.store / "profile.npz"
    src = Days(run.root, sorted(set(history + recent + days)), History.keys(profile))
    prof = LevelHistory.load(profile, src.keys)
    window = Window(src)
    for d in history:
        window.append(d, src.grid(d))
    links = past_links(src, window, TEST)
    for d in recent:
        if d >= TEST:
            window.append(d, src.grid(d))
    models = regressors(run)

    def observed(day):
        # Giữ độ chính xác của số đo gốc khi phân mức tại các ngưỡng 0,2 / 0,4 / 0,6.
        values = np.full(src.n * 96, np.nan, "d")
        if day <= days[-1]:
            f, r, s = src.load(day, False)
            values[96 * r + s] = f.congestion.to_numpy("d")
        return values

    current = observed(days[0])
    for day in days:
        f, r, s = src.load(day, labels=False, with_quality=True)
        grid = current.astype("f")
        window.append(day, grid)
        base = extend_base(day, f, r, s, grid, window, links)
        cur = prof.at(day, r, s, 0)
        answers = {}
        for h in H:
            v = make_features(day, r, s, h, base, window, prof, cur)
            pred = index_prediction(run, models, h, v)
            answers[h] = {"Final_22": pred}
            if scoring:
                answers[h].update(
                    giu_nguyen=f.congestion.to_numpy("d"), lich_su_22=v["hist"].astype("d")
                )
            del v
        # Sau khi dự báo cả ba tầm mới tra số đo ở đích. Qua 28/12 chỉ xuất dự báo.
        following = observed(day + DAY) if scoring or day < days[-1] else None
        for h in H:
            truth = lookup(current, following, r, s + h // 15) if scoring else None
            yield day, h, f, answers[h], truth
        current = following
        del f, grid, base, cur, answers
        gc.collect()


def new_day(run, day, write_bq=False):
    """Đọc Gold sau khi kết thúc ngày. Dùng đúng checkpoint Final_22."""
    require(day > END, "Các ngày đến 28/12 thuộc kỳ đã chốt")
    cutoff = datetime.combine(day + DAY, time(8), tzinfo=VIETNAM)
    require(datetime.now(VIETNAM) >= cutoff, f"Chờ Gold cập nhật sau {cutoff}")
    restore(run)
    hist = TRAIN_CACHES[1]
    split_verified(run, (run.home / "data" / hist["file"], hist), VALID, TEST - DAY, False)
    client = login()
    path, source = read_gold(
        run, client, day - 7 * DAY, day, "refresh_" + day.isoformat(), 3_000_000_000
    )
    slots, counts = clean_audit(path)
    require(
        len(counts) == 8
        and all(
            g.slot.min() < "02:00" and g.slot.max() >= "23:00" for _, g in slots.groupby("date")
        ),
        "Thiếu đầu hoặc cuối ngày. Kiểm tra Gold.",
    )
    # Ngày 29 cần 22/12 làm độ trễ. Giữ nguyên mốc 22/12 của bộ Final_22.
    split_file(path, run.root, max(TEST, day - 7 * DAY), day, evaluation=False)
    run.eval_version = "tv1_final22_refresh_v1"
    stamp = pd.Timestamp.now(tz="UTC").floor("us")
    folder = run.store.parent / ("forecast_" + run.runid) / day.isoformat()
    folder.mkdir(parents=True, exist_ok=False)
    for d, h, f, values, _ in forecast_days(run, [day]):
        run.items.append(save_forecast(run, f, d, h, values["Final_22"], folder, stamp))
    hashes = {x["file"]: checksum(folder / x["file"]) for x in run.items}
    write_json(
        folder / "complete.json",
        dict(
            first=day,
            last=day,
            created_at=stamp,
            used=[day],
            model=run.signature,
            model_version=run.version,
            eval_version=run.eval_version,
            source=source,
            predictions=run.items,
            sha256=hashes,
            n_eval=0,
        ),
    )
    print("Đã lưu", folder, run.version)
    if write_bq:
        from .publish import append_day

        print(
            "TV4 chọn phiên bản mới nhất. Dữ liệu hiển thị sẽ chuyển sang đợt mới khi xuất lại CSV."
        )
        consent = input(f"Nhập GHI {day} để thêm ngày trống vào BigQuery. ").strip()
        if consent == f"GHI {day}":
            append_day(client, run, day, folder, hashes, stamp)
            return folder
    print("Chưa ghi BigQuery.")
    return folder


def main(argv=None):
    arg = parser("Kiểm tra dự báo đã lưu hoặc tạo dự báo ngày mới. Không học lại.")
    which = arg.add_mutually_exclusive_group()
    which.add_argument(
        "--period", choices=["23_28", "29"], help="Mặc định kiểm tra bộ 23_28 đã lưu"
    )
    which.add_argument(
        "--date", type=date.fromisoformat, help="Ngày gốc sau kỳ đã chốt, dạng YYYY-MM-DD"
    )
    arg.add_argument("--result", help="Tên dashboard_... cho kỳ 23_28")
    mode = arg.add_mutually_exclusive_group()
    mode.add_argument("--write-bq", action="store_true", help="Ghi có xác nhận")
    mode.add_argument(
        "--verify-bq", action="store_true", help="Đối chiếu BigQuery kỳ 23_28, chỉ đọc"
    )
    args = arg.parse_args(argv)
    with session(args.work) as run:
        if args.date or args.period == "29":
            if args.result or args.verify_bq:
                arg.error("--result và --verify-bq chỉ dùng cho 23_28")
            return new_day(run, args.date or END + DAY, args.write_bq)
        from .publish import process

        process(run, args.result or RESULT, verify_bq=args.verify_bq, write_bq=args.write_bq)


if __name__ == "__main__":
    main()
