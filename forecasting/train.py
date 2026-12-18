"""Huấn luyện mỗi tầm 15/30/60 phút một mô hình LightGBM, chấm trên 7 ngày cuối.

    python -m forecasting.train                 # dùng parquet do extract.py tạo
    python -m forecasting.train --write-bq      # ghi thêm bảng đánh giá vào traffic_forecast.evaluation

Sinh ra trong $FORECAST_WORK: lgbm_h{15,30,60}.txt, profile_h{15,30,60}.parquet, eval_full.csv
"""
import argparse
import time

import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from .config import CUT, HORIZONS, LOCATION, PROJECT, VAL_START, WORK
from .evaluate import score_all, write_evaluation
from .extract import OUT as DEFAULT_DATA
from .features import FEATS_BASE, FEATS_H, add_hist, assign_folds, make_profile, prepare

PARAMS = dict(objective='regression', metric='mae', learning_rate=0.05,
              num_leaves=127, min_data_in_leaf=200,
              feature_fraction=0.8, bagging_fraction=0.8, bagging_freq=1,
              lambda_l2=1.0, verbose=-1, num_threads=-1, seed=42)


def load(path) -> pd.DataFrame:
    cols = (['osm_way_id', 'direction', 'ts_15min', 'road_name'] + FEATS_BASE
            + [f'target_{h}min' for h in HORIZONS])
    tbl = pq.read_table(path, columns=cols, read_dictionary=['highway', 'road_name'])  # category: đỡ RAM
    return prepare(tbl.to_pandas())


def train_one(df, h, n_fit, n_val, max_rounds, seed=42):
    tgt = f'target_{h}min'
    end = df['ts_15min'] + pd.Timedelta(minutes=h)          # lúc đáp án xảy ra
    ok = df[tgt].notna().to_numpy()                         # bỏ dòng trống theo từng tầm
    # Dòng học: đáp án xảy ra trước tập kiểm định. Dòng kiểm định: đáp án xảy ra trước tập test.
    fit_idx = np.flatnonzero(ok & (end <= VAL_START).to_numpy())
    val_idx = np.flatnonzero(ok & (df['ts_15min'] >= VAL_START).to_numpy() & (end <= CUT).to_numpy())
    rng = np.random.default_rng(seed)
    fit_idx = rng.choice(fit_idx, min(n_fit, len(fit_idx)), replace=False)
    val_idx = rng.choice(val_idx, min(n_val, len(val_idx)), replace=False)
    fit, val = df.iloc[fit_idx].copy(), df.iloc[val_idx].copy()

    S, Fo = make_profile(df, h, VAL_START)                  # hồ sơ lịch sử chỉ từ các ngày học
    add_hist(fit, S, Fo, oof=True)
    add_hist(val, S, Fo, oof=False)

    dtr = lgb.Dataset(fit[FEATS_H], fit[tgt])
    dva = lgb.Dataset(val[FEATS_H], val[tgt], reference=dtr)
    t0 = time.time()
    model = lgb.train(PARAMS, dtr, num_boost_round=max_rounds, valid_sets=[dva],
                      callbacks=[lgb.early_stopping(50), lgb.log_evaluation(100)])
    print(f'h={h}: {time.time() - t0:.0f}s | số cây tốt nhất = {model.best_iteration} '
          f'| MAE kiểm định = {model.best_score["valid_0"]["l1"]:.4f}')
    model.save_model(str(WORK / f'lgbm_h{h}.txt'))
    S.to_parquet(WORK / f'profile_h{h}.parquet')            # predict.py nạp lại, không tính lại
    return model, S


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data', default=str(DEFAULT_DATA))
    ap.add_argument('--n-fit', type=int, default=2_000_000, help='số dòng lấy mẫu để học mỗi tầm')
    ap.add_argument('--n-val', type=int, default=500_000)
    ap.add_argument('--max-rounds', type=int, default=1500)
    ap.add_argument('--write-bq', action='store_true')
    args = ap.parse_args(argv)

    WORK.mkdir(parents=True, exist_ok=True)
    df = load(args.data)
    assign_folds(df)
    print(f'{len(df):,} dòng | RAM df ≈ {df.memory_usage(deep=True).sum() / 1e9:.1f} GB')

    models, profiles = {}, {}
    for h in HORIZONS:
        models[h], profiles[h] = train_one(df, h, args.n_fit, args.n_val, args.max_rounds)

    test = df[(df['ts_15min'] >= CUT) & df['congestion'].notna()].copy()    # 7 ngày cuối
    for h in HORIZONS:
        add_hist(test, profiles[h], None, oof=False)
        m = models[h]
        test[f'pred_{h}'] = np.clip(m.predict(test[FEATS_H], num_iteration=m.best_iteration), 0, 1)

    ev = score_all(df, test)
    ev.to_csv(WORK / 'eval_full.csv', index=False)
    pd.set_option('display.width', 200)
    print(ev.drop(columns=['eval_start', 'eval_end', 'created_at']).round(4).to_string(index=False))

    if args.write_bq:
        from google.cloud import bigquery
        write_evaluation(bigquery.Client(project=PROJECT, location=LOCATION), ev)
        print(f'Đã ghi {len(ev)} dòng vào traffic_forecast.evaluation')


if __name__ == '__main__':
    main()
