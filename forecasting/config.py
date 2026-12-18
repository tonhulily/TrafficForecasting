"""Cấu hình chung. KHÔNG chứa khoá/API key: xác thực bằng tài khoản Google (xem README)."""
import os
from pathlib import Path

import pandas as pd

PROJECT = os.environ.get('GCP_PROJECT', 'project-1e7fe284-72ce-467c-baf')
LOCATION = 'us-central1'
SRC_TABLE = f'{PROJECT}.traffic_gold.features_15min'
DS = f'{PROJECT}.traffic_forecast'          # dataset ghi kết quả (predictions, evaluation)

# Thư mục chứa parquet, mô hình, hồ sơ lịch sử. Đổi bằng biến môi trường FORECAST_WORK
# (ví dụ trong Colab: thư mục trên Google Drive để không mất khi phiên kết thúc).
WORK = Path(os.environ.get('FORECAST_WORK', 'artifacts'))

HORIZONS = (15, 30, 60)                     # phút
VN_TZ = 'Asia/Ho_Chi_Minh'
MODEL_VERSION = 'lgbm_hist_v1'

# Giai đoạn dữ liệu huấn luyện (ngày Việt Nam), theo mục 1 của TV1_VIEC_CAN_LAM.md
DATA_START, DATA_END = '2026-11-05', '2026-12-15'
SKIP_DAYS = ('2026-11-07', '2026-11-09')    # hai ngày thiếu nhiều lượt crawl
VAL_START_VN = '2026-12-02'                 # đầu tập kiểm định (dùng cho early stopping)
TEST_START_VN = '2026-12-09'                # đầu tập test: 7 ngày cuối, không dùng để học
TEST_END_VN = '2026-12-15'


def vn_midnight_utc(day: str) -> pd.Timestamp:
    """00:00 giờ Việt Nam của `day`, đổi sang UTC (ts_15min trong BigQuery là UTC)."""
    return pd.Timestamp(day, tz=VN_TZ).tz_convert('UTC')


VAL_START = vn_midnight_utc(VAL_START_VN)   # = 2026-12-01 17:00 UTC
CUT = vn_midnight_utc(TEST_START_VN)        # = 2026-12-08 17:00 UTC

BQ_MAX_BYTES = 10 * 10**9                   # chốt chặn: truy vấn quét quá 10 GB sẽ bị từ chối
