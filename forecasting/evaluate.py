"""Chỉ số đánh giá, bảng so sánh với hai cách đoán đơn giản, chấm theo đoạn và theo cả con đường."""
import datetime as dt

import numpy as np
import pandas as pd

from .config import CUT, DS, HORIZONS, TEST_END_VN, TEST_START_VN
from .features import KEY

LEVELS = [0.2, 0.4, 0.6]       # Thoảng < 0,2 · Đông · Ùn · Tắc >= 0,6
NAMES = {'giu_nguyen_hien_tai': 'persist', 'trung_binh_lich_su': 'hist', 'lightgbm_hist': 'pred'}


def metrics(y: np.ndarray, p: np.ndarray) -> dict:
    err = p - y
    ly, lp = np.digitize(y, LEVELS), np.digitize(p, LEVELS)      # mức 0..3, mức 3 = Tắc
    jam_t, jam_p = (ly == 3), (lp == 3)
    hit = (jam_t & jam_p).sum()
    return dict(
        n=len(y), mae=np.abs(err).mean(), rmse=np.sqrt((err ** 2).mean()),
        trung_dung_muc=(ly == lp).mean(),
        bat_duoc_ca_tac=hit / jam_t.sum() if jam_t.sum() else np.nan,   # trong các lần tắc thật, báo trước được bao nhiêu
        bao_tac_la_dung=hit / jam_p.sum() if jam_p.sum() else np.nan,   # trong các lần báo tắc, bao nhiêu lần tắc thật
    )


def eval_table(t0: pd.DataFrame, name: str, prefix: str) -> pd.DataFrame:
    """Chấm theo từng đoạn. Cần cột target_{h}min, {prefix}_{h}, is_peak."""
    rows = []
    for h in HORIZONS:
        t = t0.dropna(subset=[f'target_{h}min', f'{prefix}_{h}'])      # bỏ dòng trống theo từng tầm
        for scope, s in (('cả ngày', t), ('giờ cao điểm', t[t['is_peak']])):
            rows.append(dict(model=name, horizon_min=h, scope=scope,
                             **metrics(s[f'target_{h}min'].to_numpy(), s[f'{prefix}_{h}'].to_numpy())))
    return pd.DataFrame(rows)


def road_eval(te: pd.DataFrame, name: str, prefix: str) -> pd.DataFrame:
    """Chấm theo cả con đường: trung bình các đoạn cùng road_name ở mỗi mốc 15 phút."""
    rows = []
    for h in HORIZONS:
        t = te.dropna(subset=[f'target_{h}min', f'{prefix}_{h}', 'road_name'])
        g = (t.groupby(['road_name', 'ts_15min'], observed=True)
               .agg(y=(f'target_{h}min', 'mean'), p=(f'{prefix}_{h}', 'mean'), pk=('is_peak', 'max'))
               .reset_index().dropna(subset=['y', 'p']))
        for scope, s in (('cả ngày', g), ('giờ cao điểm', g[g['pk'].astype(bool)])):
            rows.append(dict(model=name, horizon_min=h, scope=scope,
                             **metrics(s['y'].to_numpy(), s['p'].to_numpy())))
    return pd.DataFrame(rows)


def hist_baseline(df: pd.DataFrame, te: pd.DataFrame, h: int) -> np.ndarray:
    """Cách đoán 'trung bình lịch sử': trung bình của tuyến, cùng giờ, tách ngày thường / cuối tuần,
    chỉ tính từ các ngày học (đáp án xảy ra trước CUT)."""
    tgt = f'target_{h}min'
    end = df['ts_15min'] + pd.Timedelta(minutes=h)
    tr = df.loc[df[tgt].notna() & (end <= CUT), KEY + [tgt]]
    prof = tr.groupby(KEY)[tgt].mean().rename('hist').reset_index()
    way = tr.groupby(['osm_way_id', 'direction'])[tgt].mean().rename('wm').reset_index()
    x = te[KEY].merge(prof, on=KEY, how='left').merge(way, on=['osm_way_id', 'direction'], how='left')
    return x['hist'].fillna(x['wm']).fillna(tr[tgt].mean()).to_numpy()


def score_all(df: pd.DataFrame, test: pd.DataFrame) -> pd.DataFrame:
    """Bảng đánh giá đầy đủ (đoạn + cả con đường) cho mô hình và hai cách đoán đơn giản.
    `test` cần có pred_15/30/60 của mô hình."""
    cols = (['osm_way_id', 'direction', 'ts_15min', 'is_weekend', 'minute_of_day', 'is_peak', 'congestion',
             'road_name'] + [f'target_{h}min' for h in HORIZONS] + [f'pred_{h}' for h in HORIZONS])
    te = test[cols].copy()
    for h in HORIZONS:
        te[f'persist_{h}'] = te['congestion']
        te[f'hist_{h}'] = hist_baseline(df, te, h)
    parts = []
    for name, prefix in NAMES.items():
        a, b = eval_table(te, name, prefix), road_eval(te, name, prefix)
        a['granularity'], b['granularity'] = 'doan', 'duong'
        parts += [a, b]
    ev = pd.concat(parts, ignore_index=True)
    ev['n'] = ev['n'].astype('int64')
    ev['eval_start'] = dt.date.fromisoformat(TEST_START_VN)
    ev['eval_end'] = dt.date.fromisoformat(TEST_END_VN)
    ev['created_at'] = pd.Timestamp.now(tz='UTC')
    return ev[['granularity', 'model', 'horizon_min', 'scope', 'n', 'mae', 'rmse', 'trung_dung_muc',
               'bat_duoc_ca_tac', 'bao_tac_la_dung', 'eval_start', 'eval_end', 'created_at']]


def write_evaluation(client, ev: pd.DataFrame) -> None:
    """Ghi (thay toàn bộ) vào traffic_forecast.evaluation. Bảng nhỏ nên dùng WRITE_TRUNCATE."""
    from google.cloud import bigquery as bq
    schema = [bq.SchemaField('granularity', 'STRING'), bq.SchemaField('model', 'STRING'),
              bq.SchemaField('horizon_min', 'INT64'), bq.SchemaField('scope', 'STRING'),
              bq.SchemaField('n', 'INT64'), bq.SchemaField('mae', 'FLOAT64'), bq.SchemaField('rmse', 'FLOAT64'),
              bq.SchemaField('trung_dung_muc', 'FLOAT64'), bq.SchemaField('bat_duoc_ca_tac', 'FLOAT64'),
              bq.SchemaField('bao_tac_la_dung', 'FLOAT64'), bq.SchemaField('eval_start', 'DATE'),
              bq.SchemaField('eval_end', 'DATE'), bq.SchemaField('created_at', 'TIMESTAMP')]
    cfg = bq.LoadJobConfig(schema=schema, write_disposition='WRITE_TRUNCATE')
    client.load_table_from_dataframe(ev, f'{DS}.evaluation', job_config=cfg).result()
