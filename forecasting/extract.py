"""Lấy dữ liệu huấn luyện từ BigQuery MỘT LẦN rồi lưu ra parquet (cả nhóm dùng chung 1 TiB miễn phí/tháng).

    python -m forecasting.extract            # quét ~3,3 GB, ghi vào $FORECAST_WORK/features_*.parquet
    python -m forecasting.extract --dry-run  # chỉ ước tính dung lượng quét
"""
import argparse

import pyarrow as pa
import pyarrow.parquet as pq
from google.cloud import bigquery

from .config import (BQ_MAX_BYTES, DATA_END, DATA_START, LOCATION, PROJECT, SKIP_DAYS, SRC_TABLE, WORK)

SQL = f"""
SELECT osm_way_id, direction, ts_15min, date, congestion, lag_1, lag_2, lag_3, lag_4, rolling_mean_1h,
       same_time_yesterday, same_time_last_week, minute_of_day, dow, is_weekend, is_peak, highway, road_name,
       n_sources, target_15min, target_30min, target_60min
FROM `{SRC_TABLE}`
WHERE date BETWEEN '{DATA_START}' AND '{DATA_END}'
  AND date NOT IN ({', '.join(repr(d) for d in SKIP_DAYS)})   -- hai ngày thiếu nhiều lượt crawl
  AND IFNULL(imputed_share, 0) = 0                           -- bỏ ô nội suy (tính từ cả mốc phía sau)
"""
OUT = WORK / f"features_{DATA_START.replace('-', '')}_{DATA_END.replace('-', '')}.parquet"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--force', action='store_true', help='chạy lại dù file parquet đã tồn tại')
    args = ap.parse_args(argv)

    client = bigquery.Client(project=PROJECT, location=LOCATION)
    if args.dry_run:
        job = client.query(SQL, job_config=bigquery.QueryJobConfig(dry_run=True, use_query_cache=False))
        print(f'Sẽ quét ~{job.total_bytes_processed / 1e9:.2f} GB')
        return
    if OUT.exists() and not args.force:
        print(f'{OUT} đã có, bỏ qua (dùng --force để chạy lại).')
        return
    WORK.mkdir(parents=True, exist_ok=True)

    job = client.query(SQL, job_config=bigquery.QueryJobConfig(maximum_bytes_billed=BQ_MAX_BYTES))
    rows = job.result()
    from google.cloud import bigquery_storage                      # tải song song, nhanh hơn REST rất nhiều
    bqs = bigquery_storage.BigQueryReadClient()
    writer, n = None, 0
    for batch in rows.to_arrow_iterable(bqstorage_client=bqs):
        if writer is None:
            writer = pq.ParquetWriter(OUT, batch.schema, compression='zstd')
        writer.write_table(pa.Table.from_batches([batch]))
        n += batch.num_rows
        print(f'{n:,} dòng', end='\r')
    writer.close()
    print(f'\nXong: {n:,} dòng -> {OUT}')


if __name__ == '__main__':
    main()
