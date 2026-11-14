# Chạy xử lý hằng ngày trên Windows:
#   1. Đồng bộ từ bucket về lake\bronze\server: CHỈ parsed/ và manifest/ (pipeline không dùng raw/, raw nằm trên bucket)
#   2. Build image nếu chưa có hoặc Dockerfile/requirements đã đổi
#   3. Chạy pipeline Spark trong Docker, đọc/ghi thẳng D:\TrafficForecasting\lake (tự chọn ngày mới/thay đổi,
#      cuối cùng chạy bộ kiểm tra tính đúng; kiểm tra FAIL thì dừng và không lưu trạng thái)
#   4. Đẩy silver/ và gold/ lên bucket để cả nhóm dùng chung, không phụ thuộc laptop
#
# Cách dùng (PowerShell, tại thư mục gốc repo):
#   .\processing\run_daily.ps1                                # chỉ ngày mới / thay đổi
#   .\processing\run_daily.ps1 -Full                          # xử lý lại toàn bộ (khi đổi quy tắc)
#   .\processing\run_daily.ps1 -NoSync -Full -FromStep gold   # chạy lại từ 1 bước, không đồng bộ / không đẩy bucket
# Yêu cầu: Docker Desktop đang chạy; gcloud CLI đã đăng nhập (gcloud auth login).
param([switch]$Full, [string[]]$Dates, [string]$FromStep, [switch]$NoSync)

$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$Bucket = "gs://hanoi-traffic-data-project-1e7fe284-72ce-467c-baf"
$Image = "traffic-processing:latest"

$gcloud = Join-Path $env:LOCALAPPDATA "Google\Cloud SDK\google-cloud-sdk\bin"
if (Test-Path $gcloud) { $env:Path = "$gcloud;$env:Path" }

if (-not $NoSync) {
  Write-Host "== 1. Dong bo parsed/ + manifest/ tu bucket -> lake\bronze\server"
  foreach ($layer in "parsed", "manifest") {
    New-Item -ItemType Directory -Force "$Repo\lake\bronze\server\$layer" | Out-Null
    gcloud storage rsync --recursive --exclude='.*\.tmp$' "$Bucket/landing/$layer" "$Repo\lake\bronze\server\$layer"
    if ($LASTEXITCODE -ne 0) { throw "Dong bo bucket loi ($layer)" }
  }
}

Write-Host "== 2. Image Docker"
try { docker info *> $null } catch {}
if ($LASTEXITCODE -ne 0) { throw "Docker Desktop chua chay: mo Docker Desktop, doi bieu tuong chuyen sang 'running' roi chay lai." }
$hash = (Get-FileHash "$Repo\processing\Dockerfile").Hash.Substring(0, 12) + (Get-FileHash "$Repo\processing\requirements.txt").Hash.Substring(0, 12)
# (PowerShell 5.1 làm mất dấu " trong tham số truyền cho docker, nên đọc nhãn dạng JSON)
$current = $null
try { $labels = docker image inspect $Image --format "{{json .Config.Labels}}" 2>$null | ConvertFrom-Json; $current = $labels.build_hash } catch {}
if ($current -ne $hash) {
  Write-Host "   build lai image (Dockerfile/requirements thay doi hoac chua co)"
  docker build -t $Image --label "build_hash=$hash" -f "$Repo\processing\Dockerfile" $Repo
  if ($LASTEXITCODE -ne 0) { throw "Build image loi" }
}

Write-Host "== 3. Chay pipeline"
$extra = @()
if ($Full) { $extra += "--full" }
if ($Dates) { $extra += @("--dates") + $Dates }
if ($FromStep) { $extra += @("--from-step", $FromStep) }
docker run --rm -v "${Repo}:/work" -e LAKE_DIR=/work/lake $Image python -m processing.run_daily @extra
if ($LASTEXITCODE -ne 0) { throw "Pipeline loi" }

if (-not $NoSync) {
  Write-Host "== 4. Day silver/ va gold/ len bucket"
  foreach ($layer in "silver", "gold") {
    # xoá trên bucket các file không còn ở máy (Spark ghi đè partition tạo tên file mới) – chỉ trong silver/, gold/
    gcloud storage rsync --recursive --delete-unmatched-destination-objects --exclude='.*\.crc$|.*_SUCCESS$' `
      "$Repo\lake\$layer" "$Bucket/$layer"
    if ($LASTEXITCODE -ne 0) { throw "Day $layer len bucket loi" }
  }
}
Write-Host "== Xong"
