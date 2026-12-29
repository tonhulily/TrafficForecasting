"""Final_22 · lịch học, hợp đồng dữ liệu và đường dẫn do các notebook tạo."""

import argparse
import os
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np

PROJECT = "project-1e7fe284-72ce-467c-baf"
LOCATION = "us-central1"
TABLE = PROJECT + ".traffic_gold.features_15min"
MAX_BYTES = 5_000_000_000
NTRAIN, NVAL, ROUNDS, LEAVES, REG_ROUNDS = 50000, 40000, 320, 63, 520
THREADS = min(2, os.cpu_count() or 2)
REV = "TV1_final_20261221_r2"

CUT = np.array([0.2, 0.4, 0.6], dtype="d")
NAMES = ["Thoáng", "Đông", "Ùn", "Tắc"]


TZ = "Asia/Ho_Chi_Minh"
DAY = timedelta(days=1)
H = (15, 30, 60)
KEY = ["osm_way_id", "direction"]
LABELS = [f"target_{h}min" for h in H]
QUALITY = ["share_tomtom_derived", "share_both_sources", "here_quality", "n_obs_5min"]
COLUMNS = KEY + ["ts_15min", "date", "congestion", "is_peak", "road_name", "highway", "n_sources"]
BEGIN, VALID, BLEND, TEST, END = map(
    date.fromisoformat, ("2026-11-05", "2026-12-16", "2026-12-19", "2026-12-23", "2026-12-28")
)
INCIDENT = date(2026, 12, 10)
BAD = {date(2026, 11, 7), date(2026, 11, 9), INCIDENT}
EXCLUSION_REASON = (
    "Sự cố API ngày 10/12/2026 theo xác nhận của nhóm, loại toàn ngày theo giờ Việt Nam."
)
assert BEGIN < INCIDENT < VALID < BLEND < TEST <= END and INCIDENT in BAD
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


ORIG_SIG = "21209c3ca1d2eed4ea8bac7c0b8d9924cde09b307cbdff517dba5dde8ceec437"
FEATURES = [
    "now",
    "lag1",
    "lag2",
    "lag3",
    "lag4",
    "lag8",
    "d15",
    "d30",
    "d60",
    "d120",
    "acc",
    "obs1h",
    "mean1h",
    "sd1h",
    "range1h",
    "peak",
    "slot",
    "sin_day",
    "cos_day",
    "weekday",
    "weekend",
    "direction",
    "highway",
    "sources",
    "street",
    "peers",
    "n_street",
    "street_d30",
    "x_peer",
    "city",
    "city_d30",
    "road_type_mean",
    "yesterday",
    "lastweek",
    "share_tomtom_derived",
    "share_both_sources",
    "here_quality",
    "n_obs_5min",
    "road_sd",
    "road_jam",
    "road_slow",
    "road_zero",
    "way_other_dir",
    "way_dir_gap",
    "link_n",
    "link_strength",
    "link_mean",
    "link_gap",
    "link_jam",
    "link_d30",
    "hist",
    "hist_n",
    "hist_sd",
    "hist_jam",
    "hist_near",
    "way_mean",
    "target_we",
    "target_slot",
    "local_p0",
    "local_p1",
    "local_p2",
    "local_p3",
    "yday_target",
    "week_target",
    "yday_slope",
    "week_slope",
    "hist_now",
    "hist_slope",
    "anom_now",
    "anom_target",
    "anom_smooth",
    "expected_change",
    "yday_diff",
    "week_diff",
    "hist_spread",
    "network_anom",
    "share_zero",
    "share_multi",
    "network_expected",
    "relative_anom",
]
TRAIN_CACHES = [
    {
        "file": "train_eval_8cec44604b0d5709e993_9c43dda1a2b01dd9.parquet",
        "n": 17678327,
        "sha256": "9c43dda1a2b01dd9b5fcef5aa207cc4f0085286802120c963a2a67e7babd5409",
        "size": 418387740,
    },
    {
        "file": "followup_aaca1cad5e37df2a0053_f51249df741c0a07.parquet",
        "n": 3266834,
        "sha256": "f51249df741c0a0704abd28a84e06a2acb863154955a8f9b5bf6405051a2b8d8",
        "size": 68237783,
    },
]
DAILY_COUNTS = (466499, 467798, 467438, 466466, 464336, 466815)
REF_FOLDER = "refresh_20261229_103926_824582"
REF_VERSION = "tv1_refresh_dec_v1"


# Tham chiếu đúng bản đã công bố. Bản học lại có mã riêng dù cùng lịch học.
SIG = "ea01ae63131c6cdf27b0f150a72260f1602c1e7b17e490d8aeab8200d2fe5aa5"
MODEL_HASH = "fcd0488af00d6637172f49e8d6a584904c6b7314f636cf0e5bdf1ae0cdcae895"
OBS_SHA = "734f807aaf022a598fcf2dfdd3fd5418da1053842c03d8b114ef3136c79ea46f"
EVAL_VERSION = "tv1_final22_23_28_v1"
NEW = EVAL_VERSION + "_" + SIG[:12]
OLD = REF_VERSION + "_" + ORIG_SIG[:12]
OLD_CREATED = "2026-12-29T03:43:10.368000Z"
RELEASE_CREATED = "2026-12-29T09:47:59.301340Z"
RELEASE = Path("TV1_thu_nghiem_2212") / SIG[:16]
RESULT = "dashboard_20261229_165838_807178_aae9a2"
DAYS = dates(TEST, END)
EXPECTED = {(d, h): n for d, n in zip(DAYS, DAILY_COUNTS) for h in H}
PC = "date forecast_ts target_ts horizon_min osm_way_id direction congestion_pred model_version created_at".split()
PT = "DATE TIMESTAMP TIMESTAMP INT64 INT64 INT64 FLOAT64 STRING TIMESTAMP".split()
EC = "granularity model horizon_min scope n mae rmse trung_dung_muc bat_duoc_ca_tac bao_tac_la_dung eval_start eval_end created_at".split()
ET = "STRING STRING INT64 STRING INT64 FLOAT64 FLOAT64 FLOAT64 FLOAT64 FLOAT64 DATE DATE TIMESTAMP".split()
DB = PROJECT + ".traffic_forecast"
PRED, EVAL = DB + ".predictions", DB + ".evaluation"
REGION = LOCATION


def parser(description):
    arg = argparse.ArgumentParser(description=description)
    arg.add_argument(
        "--work",
        type=Path,
        default=os.environ.get("FORECAST_WORK", "artifacts"),
        help="Thư mục tv1_forecasting, trên Drive hoặc máy cá nhân",
    )
    return arg


@dataclass
class Run:
    work: Path
    cache: Path
    signature: str = SIG
    eval_version: str = EVAL_VERSION
    store: Path | None = None
    settings: dict = field(default_factory=dict)
    cols: list = field(default_factory=list)
    items: list = field(default_factory=list)

    def __post_init__(self):
        self.work = Path(self.work).expanduser().resolve()
        self.home = self.work / REV
        self.data = self.work / "final22_cache"
        self.store = self.store or self.work / RELEASE / "models"
        self.runid = datetime.now(VIETNAM).strftime("%Y%m%d_%H%M%S_%f")
        self.root = self.cache / "days"
        self.samples = self.cache / "samples"
        self.out = self.cache / "output"
        self.out.mkdir(parents=True)
        self.force_read = False

    @property
    def version(self):
        return self.eval_version + "_" + self.signature[:12]


@contextmanager
def session(work):
    with tempfile.TemporaryDirectory(prefix="tv1_final22_") as tmp:
        yield Run(work, Path(tmp))
