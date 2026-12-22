"""Thiết lập TV1 và các thư mục riêng của từng lần chạy."""

import argparse
import json
import os
import re
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import lightgbm as lgb
import numpy as np

PROJECT = "project-1e7fe284-72ce-467c-baf"
LOCATION = "us-central1"
TABLE = PROJECT + ".traffic_gold.features_15min"
MAX_BYTES = 5_000_000_000
NTRAIN, NVAL, ROUNDS, LEAVES, REG_ROUNDS = 50000, 40000, 320, 63, 520
THREADS = min(6, os.cpu_count() or 2)
# Giữ khóa lưu mô hình vì tập học và cách học không đổi. Đánh dấu riêng kết quả chấm.
REV = "TV1_final_20261221_r2"

CUT = np.array([0.2, 0.4, 0.6], dtype="d")
NAMES = ["Thoáng", "Đông", "Ùn", "Tắc"]

ORIGINAL = "93343ee4f5f1f281c8b99245723af7086ed5e1790edf96993841e67e5ebf226c"

TZ = "Asia/Ho_Chi_Minh"
DAY = timedelta(days=1)
H = (15, 30, 60)
KEY = ["osm_way_id", "direction"]
LABELS = [f"target_{h}min" for h in H]
QUALITY = ["share_tomtom_derived", "share_both_sources", "here_quality", "n_obs_5min"]
COLUMNS = KEY + ["ts_15min", "date", "congestion", "is_peak", "road_name", "highway", "n_sources"]
BEGIN, VALID, BLEND, TEST, END = map(
    date.fromisoformat, ("2026-11-05", "2026-12-02", "2026-12-05", "2026-12-09", "2026-12-15")
)
INCIDENT = date(2026, 12, 10)
BAD = {date(2026, 11, 7), date(2026, 11, 9), INCIDENT}
EXCLUSION_REASON = (
    "Sự cố API ngày 10/12/2026 theo xác nhận của nhóm, loại toàn ngày theo giờ Việt Nam."
)
assert TEST > BLEND and INCIDENT > TEST and INCIDENT <= END
HIGHWAYS = (
    "motorway",
    "motorway_link",
    "trunk",
    "trunk_link",
    "primary",
    "primary_link",
    "secondary",
    "secondary_link",
    "tertiary",
    "tertiary_link",
    "residential",
    "unclassified",
    "service",
    "living_street",
    "road",
)


def dates(first, last):
    if first > last:
        raise ValueError("Ngày bắt đầu sau ngày kết thúc")
    return [first + i * DAY for i in range((last - first).days + 1) if first + i * DAY not in BAD]


def require(ok, message):
    if not ok:
        raise ValueError(message)


VIETNAM = ZoneInfo(TZ)
TASKS = ("level", "score", "now")
SAVE_PREDICTIONS = True
PERIODS = {
    "09_15_bo_10": ([9, 11, 12, 13, 14, 15], "tv1_6d_excl_20261210_v1", "result_6ngay_*"),
    "16_22": (list(range(16, 23)), "tv1_16_22_holdout_dec10_v1", "verify_16_22_*"),
    "23_28": (list(range(23, 29)), "tv1_refresh_dec_v1", "refresh_*"),
    "29": ([29], "tv1_refresh_dec_v1", "refresh_*"),
}
FINAL_SIGNATURE = "21209c3ca1d2eed4ea8bac7c0b8d9924cde09b307cbdff517dba5dde8ceec437"
FINAL_SETTINGS_DIGEST = "649e9143567f096e2cf292d12aebe5ba49cb478c5e9926e9ebf66c0268788871"
FINAL_SNAPSHOT = json.loads(
    '{"meta": {"source": "project-1e7fe284-72ce-467c-baf.traffic_gold.features_15min", "modified": "2026-12-22T00:38:12.988000+00:00", "first": "2026-11-05", "last": "2026-12-15", "fields": ["osm_way_id", "direction", "ts_15min", "date", "congestion", "is_peak", "road_name", "highway", "n_sources", "target_15min", "target_30min", "target_60min", "imputed_share", "share_tomtom_derived", "share_both_sources", "here_quality", "n_obs_5min"], "exclude": ["2026-11-07", "2026-11-09", "2026-12-10"], "filter": "imputed_share=0"}, "sha256": "9c43dda1a2b01dd9b5fcef5aa207cc4f0085286802120c963a2a67e7babd5409", "size": 418387740, "file": "train_eval_8cec44604b0d5709e993_9c43dda1a2b01dd9.parquet", "n": 17678327, "bytes_est": 2482382028, "read_bytes": 2483027968, "cached": false}'
)


@dataclass
class Run:
    """Một lần chạy, không tạo thư mục hoặc kết nối Cloud khi import."""

    work: Path
    cache: Path
    period: str
    result: str = ""
    force_read: bool = False
    signature: str = FINAL_SIGNATURE
    settings_digest: str = FINAL_SETTINGS_DIGEST
    snapshot: dict = field(default_factory=lambda: dict(FINAL_SNAPSHOT))
    cols: list = field(default_factory=list)
    settings: dict = field(default_factory=dict)
    runid: str = field(default_factory=lambda: datetime.now(VIETNAM).strftime("%Y%m%d_%H%M%S_%f"))

    def __post_init__(self):
        require(self.period in PERIODS, "Giai đoạn không hợp lệ")
        require(lgb.__version__ == "4.6.0", "Cần cài lightgbm==4.6.0 theo requirements.txt")
        self.work = Path(self.work).expanduser().resolve()
        self.home = self.work / REV
        self.data = self.home / "data"
        self.old = self.work / "features_20261105_20261215.parquet"
        self.root = self.cache / "days"
        self.samples = self.cache / "samples"
        numbers, self.eval_version, self.pattern = PERIODS[self.period]
        self.evaluated = self.period in ("09_15_bo_10", "16_22")
        self.days = [date(2026, 12, k) for k in numbers]
        self.out = self.home / self.pattern.replace("*", self.runid)
        if self.result:
            require(
                Path(self.result).name == self.result and self.result not in (".", ".."),
                "Chỉ nhập tên thư mục cha của bộ kết quả.",
            )

    @property
    def store(self):
        return self.home / ("models_" + self.signature[:18])

    @property
    def version(self):
        return self.eval_version + "_" + self.signature[:12]

    def select_model(self, filename):
        """Dùng mô hình tự học lại chỉ khi người chạy chỉ rõ tệp tham chiếu."""
        obj = json.loads(Path(filename).read_text(encoding="utf-8"))
        meta = obj["snapshot"]
        require(
            meta["meta"]["source"] == TABLE and Path(meta["file"]).name == meta["file"],
            "Nguồn dữ liệu khác thiết lập",
        )
        for key in ("signature", "settings_digest"):
            require(re.fullmatch("[a-f0-9]{64}", obj[key]), "Mã mô hình không hợp lệ")
        self.signature, self.settings_digest, self.snapshot = (
            obj["signature"],
            obj["settings_digest"],
            meta,
        )


def parser(description, *, train=False):
    arg = argparse.ArgumentParser(description=description)
    arg.add_argument(
        "--work",
        type=Path,
        default=os.environ.get("FORECAST_WORK", "artifacts"),
        help="Thư mục cha của TV1_final_20261221_r2",
    )
    if not train:
        arg.add_argument(
            "--model", type=Path, help="model_ref.json nếu đã tự huấn luyện bằng train.py"
        )
    return arg


@contextmanager
def session(args, period):
    with tempfile.TemporaryDirectory(prefix="tv1_") as tmp:
        run = Run(
            args.work,
            Path(tmp),
            period,
            getattr(args, "result", ""),
            getattr(args, "force_read", False),
        )
        if getattr(args, "model", None):
            run.select_model(args.model)
        print("Thư mục Final", run.home)
        yield run


def require_complete_period(run):
    cutoff = datetime.combine(run.days[-1] + DAY, datetime.min.time(), tzinfo=VIETNAM) + timedelta(
        hours=8
    )
    require(datetime.now(VIETNAM) >= cutoff, f"Chỉ chạy sau {cutoff} khi Gold đủ dữ liệu")
