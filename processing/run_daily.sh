#!/usr/bin/env bash
# Chạy xử lý hằng ngày trên Linux (processing-vm). Cùng các bước với run_daily.ps1:
#   đồng bộ parsed/ + manifest/ từ bucket -> pipeline Spark trong Docker -> đẩy silver/ + gold/ lên bucket
#   ./processing/run_daily.sh            # chỉ ngày mới / thay đổi
#   ./processing/run_daily.sh --full     # xử lý lại toàn bộ
# Cron ví dụ (07:00 hằng ngày): 0 7 * * * cd /home/<user>/TrafficForecasting && ./processing/run_daily.sh >> logs/run_daily.log 2>&1
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
BUCKET="gs://hanoi-traffic-data-project-1e7fe284-72ce-467c-baf"
IMAGE="traffic-processing:latest"

echo "== $(date '+%F %T') 1. dong bo parsed/ + manifest/ tu bucket"
for layer in parsed manifest; do
  mkdir -p "$REPO/lake/bronze/server/$layer"
  gcloud storage rsync --recursive --exclude='.*\.tmp$' "$BUCKET/landing/$layer" "$REPO/lake/bronze/server/$layer"
done

echo "== 2. image Docker"
HASH="$(cat "$REPO/processing/Dockerfile" "$REPO/processing/requirements.txt" | sha256sum | cut -c1-24)"
if [ "$(docker image inspect "$IMAGE" --format '{{ index .Config.Labels "build_hash" }}' 2>/dev/null)" != "$HASH" ]; then
  docker build -t "$IMAGE" --label "build_hash=$HASH" -f "$REPO/processing/Dockerfile" "$REPO"
fi

echo "== 3. chay pipeline"
docker run --rm -v "$REPO:/work" -e LAKE_DIR=/work/lake "$IMAGE" python -m processing.run_daily "$@"

echo "== 4. day silver/ va gold/ len bucket"
for layer in silver gold; do
  gcloud storage rsync --recursive --delete-unmatched-destination-objects --exclude='.*\.crc$|.*_SUCCESS$' \
    "$REPO/lake/$layer" "$BUCKET/$layer"
done
