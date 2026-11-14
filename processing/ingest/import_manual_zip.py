"""Nhập dữ liệu crawl thủ công (file zip lồng zip) vào lake/bronze/manual.

- Bỏ rác do nén trên macOS (__MACOSX/, .DS_Store) và thư mục rỗng.
- File raw/parsed trùng giữa các zip: chỉ giải nén 1 lần (bỏ qua nếu đã có cùng kích thước).
- manifest/source=*/date=*.jsonl bị chia ra nhiều zip: gộp các dòng, loại trùng theo (process, run_id).
Chạy lại nhiều lần vẫn cho cùng kết quả (idempotent).

Ví dụ:
  python -m processing.ingest.import_manual_zip --zip "D:/Downloads/11-20261110T030510Z-1-001.zip" --lake lake
"""
import argparse
import io
import json
import zipfile
from pathlib import Path

SKIP = ("__MACOSX/", ".DS_Store")

def iter_inner_zips(path: Path):
    outer = zipfile.ZipFile(path)
    inner_names = [n for n in outer.namelist() if n.lower().endswith(".zip") and not n.startswith("__MACOSX")]
    if not inner_names:       
        yield path.name, outer
        return
    for n in sorted(inner_names):
        yield n.split("/")[-1], zipfile.ZipFile(io.BytesIO(outer.read(n)))

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True, nargs="+", help="1 hoặc nhiều file zip")
    ap.add_argument("--lake", default="lake")
    args = ap.parse_args()
    dest = Path(args.lake) / "bronze" / "manual"

    manifests: dict[str, dict[tuple, str]] = {} 
    written = skipped = 0
    for z in args.zip:
        for zname, zf in iter_inner_zips(Path(z)):
            n_new = 0
            for info in zf.infolist():
                name = info.filename
                if info.is_dir() or any(s in name for s in SKIP):
                    continue
                if name.startswith("manifest/"):
                    bucket = manifests.setdefault(name, {})
                    for line in zf.read(info).decode("utf-8").splitlines():
                        if not line.strip():
                            continue
                        r = json.loads(line)
                        key = (r.get("process") or r.get("source"), r.get("run_id") or r.get("ts_slot"))
                        bucket.setdefault(key, line)
                    continue
                if not (name.startswith("raw/") or name.startswith("parsed/")):
                    continue
                out = dest / name
                if out.exists() and out.stat().st_size == info.file_size:
                    skipped += 1
                    continue
                out.parent.mkdir(parents=True, exist_ok=True)
                tmp = out.with_name(out.name + ".tmp")
                tmp.write_bytes(zf.read(info))
                tmp.replace(out)
                written += 1
                n_new += 1
            print(f"{zname:<16} +{n_new} file")

    for rel, lines in manifests.items():
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        existing = {}
        if out.exists():
            for line in out.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    r = json.loads(line)
                    existing[(r.get("process") or r.get("source"), r.get("run_id") or r.get("ts_slot"))] = line
        existing.update({k: v for k, v in lines.items() if k not in existing})
        ordered = sorted(existing.values(), key=lambda l: json.loads(l).get("ts_slot", ""))
        out.write_text("\n".join(ordered) + "\n", encoding="utf-8")

    print(f"Xong: ghi {written} file, bo qua {skipped} file trung, gop {len(manifests)} manifest -> {dest}")

if __name__ == "__main__":
    main()