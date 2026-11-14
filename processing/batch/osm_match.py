"""Ghép đoạn đường TomTom và HERE vào tuyến OSM × chiều đi.

Đầu vào : lake/silver/dim_segment            (hình học mỗi seg_key, do bronze_to_silver tạo)
          lake/reference/osm/overpass_ways.json.gz (tải từ Overpass theo OSM_BBOX 1 lần, lần sau dùng lại;
          vùng đã tải ghi ở overpass_ways.meta.json – đổi OSM_BBOX thì tự tải lại và ghép lại toàn bộ đoạn)
Đầu ra  : lake/silver/dim_osm_way/data.parquet        (mỗi tuyến OSM 1 dòng: tên có dấu, loại đường, một chiều)
          lake/silver/segment_osm_match/data.parquet  (đoạn -> tuyến OSM, chiều, share)

Thuật toán (chỉ dùng numpy):
  - Chiếu toạ độ về mét quanh Hà Nội, lập lưới ô 50 m chứa các cạnh của tuyến OSM.
  - Lấy mẫu mỗi đoạn mỗi osm_sample_step_m; mỗi điểm mẫu chọn cạnh OSM gần nhất (<= osm_max_dist_m)
    có hướng lệch <= osm_max_angle_deg (cùng chiều, direction = +1) hoặc >= 180 - góc đó (ngược chiều, -1);
    đường một chiều chỉ nhận đúng chiều cho phép.
  - share của (tuyến, chiều) = tỉ lệ điểm mẫu rơi vào tuyến đó; chiều dài khớp = share × chiều dài đoạn.
  - matched_share (độ phủ) = tổng share của các tuyến có share >= osm_min_share hoặc khớp >= osm_noise_len_m.
  - Gán số liệu cho tuyến có share >= osm_min_share hoặc khớp >= osm_min_len_m.
  - seg_matched khi matched_share >= osm_min_matched và có >= 1 tuyến được gán.
    (OSM chia 1 con đường dài thành nhiều tuyến ngắn: đoạn 2 km có thể nằm trọn trên 10 tuyến, mỗi tuyến < 20%.
     Quy tắc cũ chỉ tính tuyến >= 20% nên loại nhầm các đoạn này – xem DATA_CONTRACT.md mục 3.)
Chỉ ghép các seg_key mới (chưa có trong segment_osm_match); ghép lại toàn bộ khi --rematch, khi vùng OSM đổi,
hoặc khi quy tắc ghép (các khoá osm_* trong RULES) khác lần ghép trước (lưu ở segment_osm_match/rules.json).
"""
import argparse
import gzip
import json
import math
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from processing.config import LAKE, OSM_BBOX, RULES

OVERPASS_URLS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
HIGHWAYS = ("motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street|road|"
            "motorway_link|trunk_link|primary_link|secondary_link|tertiary_link")
LAT0, LON0 = 21.01, 105.80
KX, KY = 111320.0 * math.cos(math.radians(LAT0)), 110540.0
CELL = 50.0

def proj(lon, lat):
    return (np.asarray(lon) - LON0) * KX, (np.asarray(lat) - LAT0) * KY

def _osm_paths(lake: Path) -> tuple[Path, Path]:
    d = lake / "reference" / "osm"
    return d / "overpass_ways.json.gz", d / "overpass_ways.meta.json"

def osm_cache_is_current(lake: Path) -> bool:
    """File OSM đã tải có đúng vùng OSM_BBOX hiện tại không."""
    path, meta = _osm_paths(lake)
    if not path.exists() or not meta.exists():
        return False
    return json.loads(meta.read_text())["bbox"] == list(OSM_BBOX)

def _overpass(bbox: tuple, attempts: int = 4) -> list:
    """Tải 1 ô; thử lại có chờ tăng dần, luân phiên các máy chủ Overpass (máy chủ công cộng hay quá tải/504)."""
    w, s, e, n = bbox
    q = f'[out:json][timeout:300];way["highway"~"^({HIGHWAYS})$"]({s},{w},{n},{e});out tags geom;'
    last = None
    for a in range(attempts):
        url = OVERPASS_URLS[a % len(OVERPASS_URLS)]
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": "hust-traffic-processing/1.0"})
            with urllib.request.urlopen(req, timeout=400) as r:
                return json.loads(r.read()).get("elements", [])
        except Exception as ex:
            last = ex
            wait = 30 * (a + 1)
            print(f"    loi {ex!r} tu {url}; thu lai sau {wait}s")
            time.sleep(wait)
    raise RuntimeError(f"Khong tai duoc o {bbox}: {last!r}")

def download_osm(lake: Path, grid: int = 3):
    """Chia OSM_BBOX thành grid × grid ô, tải từng ô rồi gộp (loại trùng theo id tuyến: tuyến cắt qua
    nhiều ô được trả về nguyên vẹn ở mỗi ô)."""
    path, meta = _osm_paths(lake)
    w, s, e, n = OSM_BBOX
    dx, dy = (e - w) / grid, (n - s) / grid
    ways = {}
    for i in range(grid):
        for j in range(grid):
            cell = (round(w + i * dx, 5), round(s + j * dy, 5), round(w + (i + 1) * dx, 5), round(s + (j + 1) * dy, 5))
            els = _overpass(cell)
            ways.update({el["id"]: el for el in els if el.get("type") == "way"})
            print(f"  o {i * grid + j + 1}/{grid * grid}: {len(els):,} tuyen (tong {len(ways):,})")
            time.sleep(2)                          # lịch sự với máy chủ công cộng
    body = json.dumps({"elements": list(ways.values())}).encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with gzip.open(tmp, "wb") as f:
        f.write(body)
    tmp.replace(path)
    meta.write_text(json.dumps({"bbox": list(OSM_BBOX), "n_ways": len(ways), "grid": grid,
                                "downloaded_at": time.strftime("%Y-%m-%dT%H:%M:%S")}))
    print(f"  da tai {len(ways):,} tuyen, vung {OSM_BBOX}")

def load_osm(lake: Path) -> pd.DataFrame:
    path, _ = _osm_paths(lake)
    if not osm_cache_is_current(lake):
        print(f"Tai OSM vung {OSM_BBOX} ...")
        try:
            download_osm(lake)
        except Exception as ex:
            if not path.exists():
                raise
            # không để Overpass quá tải làm dừng pipeline hằng ngày: dùng tạm mạng đường cũ, lần sau tải lại
            print(f"CANH BAO: khong tai duoc OSM moi ({ex!r}); dung tam file OSM cu, lan chay sau se thu lai.")
    data = json.loads(gzip.open(path, "rt", encoding="utf-8").read())
    rows = []
    for el in data.get("elements", []):
        if el.get("type") != "way" or not el.get("geometry"):
            continue
        t = el.get("tags", {})
        oneway = t.get("oneway", "no")
        if t.get("junction") == "roundabout" or t.get("highway") == "motorway":
            oneway = "yes" if oneway == "no" else oneway
        coords = [[p["lon"], p["lat"]] for p in el["geometry"]]
        x, y = proj([c[0] for c in coords], [c[1] for c in coords])
        rows.append({"osm_way_id": int(el["id"]), "name": t.get("name:vi") or t.get("name"),
                     "name_en": t.get("name:en"), "highway": t.get("highway"),
                     "oneway": {"yes": 1, "true": 1, "1": 1, "-1": -1}.get(oneway, 0),
                     "ref": t.get("ref"), "lanes": t.get("lanes"), "maxspeed": t.get("maxspeed"),
                     "length_m": float(np.hypot(np.diff(x), np.diff(y)).sum()),
                     "coords_json": json.dumps(coords)})
    return pd.DataFrame(rows)

class EdgeIndex:
    """Các cạnh (2 điểm liên tiếp) của mọi tuyến OSM + lưới ô vuông để tìm nhanh cạnh gần điểm."""

    def __init__(self, ways: pd.DataFrame, max_dist: float):
        x1, y1, x2, y2, wi = [], [], [], [], []
        for i, cj in enumerate(ways["coords_json"]):
            c = np.array(json.loads(cj))
            x, y = proj(c[:, 0], c[:, 1])
            x1.append(x[:-1]); y1.append(y[:-1]); x2.append(x[1:]); y2.append(y[1:])
            wi.append(np.full(len(x) - 1, i))
        self.x1, self.y1 = np.concatenate(x1), np.concatenate(y1)
        self.x2, self.y2 = np.concatenate(x2), np.concatenate(y2)
        self.way = np.concatenate(wi)
        self.bearing = np.degrees(np.arctan2(self.x2 - self.x1, self.y2 - self.y1)) % 360
        self.way_id = ways["osm_way_id"].to_numpy()
        self.oneway = ways["oneway"].to_numpy()
        grid = defaultdict(list)
        lo_x = np.floor((np.minimum(self.x1, self.x2) - max_dist) / CELL).astype(int)
        hi_x = np.floor((np.maximum(self.x1, self.x2) + max_dist) / CELL).astype(int)
        lo_y = np.floor((np.minimum(self.y1, self.y2) - max_dist) / CELL).astype(int)
        hi_y = np.floor((np.maximum(self.y1, self.y2) + max_dist) / CELL).astype(int)
        for e in range(len(self.x1)):
            for cx in range(lo_x[e], hi_x[e] + 1):
                for cy in range(lo_y[e], hi_y[e] + 1):
                    grid[(cx, cy)].append(e)
        self.grid = {k: np.array(v) for k, v in grid.items()}

    def nearest(self, px, py, bearing, max_dist, max_angle):
        """-> (way_index, direction, dist) của cạnh tốt nhất hoặc None."""
        cand = self.grid.get((int(math.floor(px / CELL)), int(math.floor(py / CELL))))
        if cand is None:
            return None
        x1, y1, x2, y2 = self.x1[cand], self.y1[cand], self.x2[cand], self.y2[cand]
        dx, dy = x2 - x1, y2 - y1
        l2 = dx * dx + dy * dy
        t = np.clip(np.where(l2 > 0, ((px - x1) * dx + (py - y1) * dy) / np.where(l2 > 0, l2, 1), 0), 0, 1)
        dist = np.hypot(x1 + t * dx - px, y1 + t * dy - py)
        diff = np.abs((self.bearing[cand] - bearing + 180) % 360 - 180)      # 0..180
        ow = self.oneway[self.way[cand]]
        fwd = (diff <= max_angle) & (ow != -1)
        rev = (diff >= 180 - max_angle) & (ow != 1)
        ok = (dist <= max_dist) & (fwd | rev)
        if not ok.any():
            return None
        score = np.where(ok, dist + 0.2 * np.minimum(diff, 180 - diff), np.inf)
        k = int(np.argmin(score))
        return int(self.way[cand[k]]), (1 if fwd[k] else -1), float(dist[k])

def sample_polyline(coords, step):
    """Điểm mẫu cách đều dọc đường + hướng đi tại điểm đó (độ, 0 = Bắc, theo chiều kim đồng hồ)."""
    c = np.asarray(coords, dtype=float)
    if len(c) < 2:
        return []
    x, y = proj(c[:, 0], c[:, 1])
    seg = np.hypot(np.diff(x), np.diff(y))
    total = seg.sum()
    if total <= 0:
        return []
    cum = np.concatenate([[0], np.cumsum(seg)])
    n = max(1, int(total // step))
    out = []
    for s in (np.arange(n) + 0.5) * (total / n):
        i = min(int(np.searchsorted(cum, s, side="right") - 1), len(seg) - 1)
        f = (s - cum[i]) / seg[i] if seg[i] > 0 else 0
        px, py = x[i] + f * (x[i + 1] - x[i]), y[i] + f * (y[i + 1] - y[i])
        b = math.degrees(math.atan2(x[i + 1] - x[i], y[i + 1] - y[i])) % 360
        out.append((px, py, b))
    return out

def polyline_length(coords) -> float:
    c = np.asarray(coords, dtype=float)
    if len(c) < 2:
        return 0.0
    x, y = proj(c[:, 0], c[:, 1])
    return float(np.hypot(np.diff(x), np.diff(y)).sum())

def match_segments(segs: pd.DataFrame, idx: EdgeIndex) -> pd.DataFrame:
    step, dmax, amax = RULES["osm_sample_step_m"], RULES["osm_max_dist_m"], RULES["osm_max_angle_deg"]
    min_share, min_len = RULES["osm_min_share"], RULES["osm_min_len_m"]
    noise_len, min_matched = RULES["osm_noise_len_m"], RULES["osm_min_matched"]
    rows = []
    for k, r in enumerate(segs.itertuples(index=False), 1):
        coords = json.loads(r.coords_json)
        samples = sample_polyline(coords, step)
        seg_len = polyline_length(coords)
        votes, dists = defaultdict(int), defaultdict(list)
        for px, py, b in samples:
            hit = idx.nearest(px, py, b, dmax, amax)
            if hit:
                votes[(hit[0], hit[1])] += 1
                dists[(hit[0], hit[1])].append(hit[2])
        n = max(len(samples), 1)
        share = {key: v / n for key, v in votes.items()}
        # độ phủ: mọi tuyến khớp đủ dài (bỏ vài điểm lẻ ở nút giao); đoạn dài đi qua nhiều tuyến OSM ngắn vẫn đủ phủ
        matched = sum(s for s in share.values() if s >= min_share or s * seg_len >= noise_len)
        # chỉ gán số liệu cho tuyến chiếm >= 20% đoạn hoặc khớp >= 100 m
        kept = {key: s for key, s in share.items() if s >= min_share or s * seg_len >= min_len}
        if not kept:
            rows.append({"source": r.source, "seg_key": r.seg_key, "osm_way_id": None, "direction": None,
                         "share": None, "mean_dist_m": None, "matched_share": round(matched, 3),
                         "seg_matched": False, "is_primary": True, "n_samples": len(samples)})
        primary = max(kept, key=kept.get) if kept else None
        for (wi, d), sh in kept.items():
            rows.append({"source": r.source, "seg_key": r.seg_key, "osm_way_id": int(idx.way_id[wi]),
                         "direction": int(d), "share": round(sh, 4),
                         "mean_dist_m": round(float(np.mean(dists[(wi, d)])), 2),
                         "matched_share": round(matched, 3), "seg_matched": matched >= min_matched,
                         "is_primary": (wi, d) == primary, "n_samples": len(samples)})
        if k % 2000 == 0:
            print(f"  da ghep {k:,}/{len(segs):,} doan")
    return pd.DataFrame(rows)

def _osm_rules() -> dict:
    return {k: v for k, v in RULES.items() if k.startswith("osm_")}

def match_rules_changed(lake: Path) -> bool:
    """Bảng ghép hiện có được tạo bằng quy tắc osm_* khác hiện tại (hoặc chưa ghi quy tắc)."""
    match_out = lake / "silver" / "segment_osm_match" / "data.parquet"
    rules_out = match_out.with_name("rules.json")
    return match_out.exists() and (not rules_out.exists() or json.loads(rules_out.read_text()) != _osm_rules())

def needs_rematch(lake: Path) -> bool:
    """Lần chạy tới sẽ phải ghép lại toàn bộ đoạn (vùng OSM hoặc quy tắc ghép đổi)."""
    return not osm_cache_is_current(lake) or match_rules_changed(lake)

def run(lake: Path = LAKE, rematch: bool = False) -> dict:
    t0 = time.time()
    seg_dir = lake / "silver" / "dim_segment"
    segs = pd.read_parquet(seg_dir, columns=["source", "seg_key", "coords_json"])
    way_out = lake / "silver" / "dim_osm_way" / "data.parquet"
    match_out = lake / "silver" / "segment_osm_match" / "data.parquet"
    rules_out = match_out.with_name("rules.json")
    rules_now = _osm_rules()

    was_current = osm_cache_is_current(lake)
    ways = load_osm(lake)
    osm_changed = (not was_current) and osm_cache_is_current(lake)
    rules_changed = match_rules_changed(lake)
    way_out.parent.mkdir(parents=True, exist_ok=True)
    ways.to_parquet(way_out, index=False)
    rematch = rematch or osm_changed or rules_changed
    if osm_changed:
        print("Mang duong OSM moi -> ghep lai toan bo doan")
    if rules_changed:
        print("Quy tac ghep OSM thay doi -> ghep lai toan bo doan")

    old = pd.read_parquet(match_out) if match_out.exists() and not rematch else None
    if old is not None:
        done = set(zip(old["source"], old["seg_key"]))
        segs = segs[[(s, k) not in done for s, k in zip(segs["source"], segs["seg_key"])]]
    print(f"OSM: {len(ways):,} tuyen | can ghep {len(segs):,} doan moi")
    if len(segs) == 0:
        return {"new_segments": 0, "rematched": False}

    idx = EdgeIndex(ways, RULES["osm_max_dist_m"])
    new = match_segments(segs, idx)
    out = pd.concat([old, new], ignore_index=True) if old is not None else new
    out["osm_way_id"] = out["osm_way_id"].astype("Int64")
    out["direction"] = out["direction"].astype("Int64")
    match_out.parent.mkdir(parents=True, exist_ok=True)
    tmp = match_out.with_name("data.parquet.tmp")
    out.to_parquet(tmp, index=False)
    tmp.replace(match_out)
    rules_out.write_text(json.dumps(rules_now))

    per_seg = new.drop_duplicates(["source", "seg_key"])
    stats = {src: round(float(g["seg_matched"].mean()), 3) for src, g in per_seg.groupby("source")}
    print(f"Ghep xong {len(per_seg):,} doan trong {time.time() - t0:.0f}s, ti le ghep duoc: {stats}")
    return {"new_segments": int(len(per_seg)), "matched_rate": stats, "rematched": rematch}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lake", default=str(LAKE))
    ap.add_argument("--rematch", action="store_true", help="ghép lại toàn bộ (khi đổi quy tắc hoặc dữ liệu OSM)")
    a = ap.parse_args()
    run(Path(a.lake), a.rematch)