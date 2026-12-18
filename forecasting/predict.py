"""Dự báo bằng mô hình đã huấn luyện (KHÔNG huấn luyện lại) rồi ghi vào traffic_forecast.predictions.

    python -m forecasting.predict                       # tự tính: từ ngày sau ngày cuối đã có, đến hết hôm qua
    python -m forecasting.predict --start 2026-12-16 --end 2026-12-28
    python -m forecasting.predict --dry-run             # chỉ đếm số dòng, không ghi

Mỗi ngày: xoá dự báo cũ của ngày đó rồi ghi lại (chạy lại bao nhiêu lần cũng không trùng dòng).
Dữ liệu mới có trên BigQuery từ khoảng 07:40 giờ Việt Nam, nên chạy sau 08:00.
"""
import argparse
import datetime as dt

import lightgbm as lgb
import numpy as np
import pandas as pd
from google.cloud import bigquery

from .config import BQ_MAX_BYTES, DS, HORIZONS, LOCATION, MODEL_VERSION, PROJECT, SRC_TABLE, VN_TZ, WORK
from .features import FEATS_BASE, FEATS_H, add_hist, prepare

SCHEMA = [bigquery.SchemaField('date', 'DATE'), bigquery.SchemaField('forecast_ts', 'TIMESTAMP'),
          bigquery.SchemaField('target_ts', 'TIMESTAMP'), bigquery.SchemaField('horizon_min', 'INT64'),
          bigquery.SchemaField('osm_way_id', 'INT64'), bigquery.SchemaField('direction', 'INT64'),
          bigquery.SchemaField('congestion_pred', 'FLOAT64'), bigquery.SchemaField('model_version', 'STRING'),
          bigquery.SchemaField('created_at', 'TIMESTAMP')]
COLS = ['osm_way_id', 'direction', 'ts_15min'] + FEATS_BASE


def load_artifacts():
    models = {h: lgb.Booster(model_file=str(WORK / f'lgbm_h{h}.txt')) for h in HORIZONS}
    profiles = {h: pd.read_parquet(WORK / f'profile_h{h}.parquet') for h in HORIZONS}
    return models, profiles


def predict_frame(df: pd.DataFrame, models, profiles, version=MODEL_VERSION) -> pd.DataFrame:
    """Từ các dòng đặc trưng (đã có đủ COLS) tạo bảng dự báo đúng cột của traffic_forecast.predictions."""
    df = prepare(df[COLS].copy())
    df = df[df['congestion'].notna()].reset_index(drop=True)          # cần giá trị hiện tại để dự báo
    created_at = pd.Timestamp.now(tz='UTC')
    parts = []
    for h in HORIZONS:
        add_hist(df, profiles[h], None, oof=False)                    # hist_h của đúng tầm h
        m = models[h]
        pred = np.clip(m.predict(df[FEATS_H], num_iteration=m.best_iteration or None), 0, 1)
        parts.append(pd.DataFrame({
            'date': df['ts_15min'].dt.tz_convert(VN_TZ).dt.date,      # ngày Việt Nam của forecast_ts
            'forecast_ts': df['ts_15min'],
            'target_ts': df['ts_15min'] + pd.Timedelta(minutes=h),
            'horizon_min': h,
            'osm_way_id': df['osm_way_id'].astype('int64'),
            'direction': df['direction'].astype('int64'),
            'congestion_pred': pred.astype('float64'),
            'model_version': version,
            'created_at': created_at,
        }))
    return pd.concat(parts, ignore_index=True)


def fetch_day(client, day: dt.date) -> pd.DataFrame:
    sql = (f"SELECT {', '.join(COLS)} FROM `{SRC_TABLE}` "
           "WHERE date = @d AND IFNULL(imputed_share, 0) = 0")        # cùng quy tắc bỏ ô nội suy như khi học
    cfg = bigquery.QueryJobConfig(query_parameters=[bigquery.ScalarQueryParameter('d', 'DATE', day)],
                                  maximum_bytes_billed=BQ_MAX_BYTES)
    return client.query(sql, job_config=cfg).to_dataframe()


def write_day(client, day: dt.date, out: pd.DataFrame) -> None:
    cfg = bigquery.QueryJobConfig(query_parameters=[bigquery.ScalarQueryParameter('d', 'DATE', day)])
    client.query(f'DELETE FROM `{DS}.predictions` WHERE date = @d', job_config=cfg).result()   # tránh trùng dòng
    load_cfg = bigquery.LoadJobConfig(schema=SCHEMA, write_disposition='WRITE_APPEND')
    client.load_table_from_dataframe(out, f'{DS}.predictions', job_config=load_cfg).result()


def last_predicted_date(client):
    return list(client.query(f'SELECT MAX(date) AS d FROM `{DS}.predictions`').result())[0].d


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--start', help='ngày Việt Nam đầu tiên, dạng YYYY-MM-DD (mặc định: sau ngày cuối đã có)')
    ap.add_argument('--end', help='ngày Việt Nam cuối cùng (mặc định: hôm qua)')
    ap.add_argument('--dry-run', action='store_true')
    args = ap.parse_args(argv)

    client = bigquery.Client(project=PROJECT, location=LOCATION)
    end = (dt.date.fromisoformat(args.end) if args.end
           else (pd.Timestamp.now(tz=VN_TZ) - pd.Timedelta(days=1)).date())
    if args.start:
        start = dt.date.fromisoformat(args.start)
    else:
        last = last_predicted_date(client)
        if last is None:
            raise SystemExit('Bảng predictions đang trống: hãy truyền --start.')
        start = last + dt.timedelta(days=1)
    if start > end:
        print(f'Đã có dự báo đến hết {start - dt.timedelta(days=1)}, không còn ngày mới (end = {end}).')
        return

    models, profiles = load_artifacts()
    for d in pd.date_range(start, end).date:
        feats = fetch_day(client, d)
        if feats.empty:
            print(f'{d}: không có dữ liệu đặc trưng (chưa cập nhật?), bỏ qua, KHÔNG xoá dự báo cũ.')
            continue
        out = predict_frame(feats, models, profiles)
        if args.dry_run:
            print(f'{d}: {len(out):,} dòng (dry-run, không ghi)')
            continue
        write_day(client, d, out)
        print(f'{d}: đã ghi {len(out):,} dòng')


if __name__ == '__main__':
    main()
