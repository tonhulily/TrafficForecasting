"""Đầu vào, hồ sơ lịch sử và các phép biến đổi dùng chung cho train.py và predict.py."""
import numpy as np
import pandas as pd

from .config import VN_TZ

FEATS_BASE = ['congestion', 'lag_1', 'lag_2', 'lag_3', 'lag_4', 'rolling_mean_1h',
              'same_time_yesterday', 'same_time_last_week', 'minute_of_day', 'dow',
              'is_weekend', 'is_peak', 'highway']
DERIVED = ['d1', 'd4', 'd_yday', 'd_week']            # xu hướng: hiện tại so với các mốc trước
FEATS = FEATS_BASE + DERIVED
FEATS_H = FEATS + ['hist_h', 'd_hist']                # thêm hồ sơ lịch sử của tuyến (theo từng tầm)
KEY = ['osm_way_id', 'direction', 'is_weekend', 'minute_of_day']   # khoá của hồ sơ lịch sử
N_FOLDS = 5


def prepare(df: pd.DataFrame) -> pd.DataFrame:
    """Ép kiểu và tạo đầu vào phái sinh. Chỉ dùng thông tin đã biết ở thời điểm dự báo."""
    for c in df.columns[df.dtypes == 'float64']:
        df[c] = df[c].astype('float32')
    for c in ('osm_way_id', 'direction', 'minute_of_day', 'dow'):
        df[c] = df[c].astype('int64')
    for c in ('is_peak', 'is_weekend'):
        df[c] = df[c].fillna(False).astype(bool)
    if str(df['highway'].dtype) != 'category':
        df['highway'] = df['highway'].astype('category')   # LightGBM tự khớp lại thứ tự nhóm của mô hình
    df['d1'] = df['congestion'] - df['lag_1']
    df['d4'] = df['congestion'] - df['lag_4']
    df['d_yday'] = df['congestion'] - df['same_time_yesterday']
    df['d_week'] = df['congestion'] - df['same_time_last_week']
    return df


def assign_folds(df: pd.DataFrame) -> None:
    """Chia các ngày Việt Nam thành N_FOLDS nhóm (dùng để tính hồ sơ lịch sử không rò rỉ)."""
    day = df['ts_15min'].dt.tz_convert(VN_TZ).dt.floor('D')
    df['fold'] = (pd.factorize(day, sort=True)[0] % N_FOLDS).astype('int8')


def make_profile(df: pd.DataFrame, h: int, limit: pd.Timestamp):
    """Trung bình đáp án theo KEY, chỉ từ các dòng mà đáp án xảy ra trước `limit`."""
    tgt = f'target_{h}min'
    end = df['ts_15min'] + pd.Timedelta(minutes=h)
    pool = df.loc[df[tgt].notna() & (end <= limit), KEY + ['fold', tgt]]
    S = pool.groupby(KEY)[tgt].agg(sum_all='sum', n_all='count').reset_index()
    Fo = pool.groupby(KEY + ['fold'])[tgt].agg(sum_fold='sum', n_fold='count').reset_index()
    return S, Fo


def add_hist(sub: pd.DataFrame, S: pd.DataFrame, Fo, oof: bool) -> None:
    """Thêm cột hist_h và d_hist vào `sub`.
    oof=True : dòng học, bỏ chính nhóm ngày của nó (tránh nhìn thấy đáp án của mình).
    oof=False: dòng kiểm định / test / dự báo thật, dùng toàn bộ ngày học."""
    x = sub[KEY + (['fold'] if oof else [])].merge(S, on=KEY, how='left')
    if oof:
        x = x.merge(Fo, on=KEY + ['fold'], how='left').fillna({'sum_fold': 0, 'n_fold': 0})
        h_val = (x['sum_all'] - x['sum_fold']) / (x['n_all'] - x['n_fold']).replace(0, np.nan)
    else:
        h_val = x['sum_all'] / x['n_all']
    sub['hist_h'] = h_val.astype('float32').to_numpy()
    sub['d_hist'] = (sub['congestion'] - sub['hist_h']).astype('float32')
