#!/usr/bin/env python3
"""Tạo dữ liệu DEMO cho dashboard (thay bằng xuất thật từ BigQuery sau).
Chạy: python3 gen_demo_data.py  (tạo các file CSV trong dashboard/data/)"""
import csv, json, math, random, datetime, os

random.seed(42)
OUT = os.path.join(os.path.dirname(__file__), "data")
os.makedirs(OUT, exist_ok=True)

START = datetime.date(2026, 11, 5)
END = datetime.date(2026, 12, 7)
BAD_DAYS = {datetime.date(2026, 11, 7), datetime.date(2026, 11, 9)}

# ---------- 1. daily.csv ----------
curve_wd = [0.18,0.15,0.12,0.10,0.12,0.18,0.28,0.44,0.50,0.42,0.32,0.30,0.30,0.31,0.33,0.36,0.44,0.52,0.54,0.45,0.35,0.30,0.26,0.21]
curve_sat = [0.16,0.14,0.12,0.11,0.12,0.15,0.20,0.26,0.32,0.36,0.38,0.37,0.36,0.35,0.36,0.38,0.42,0.46,0.44,0.36,0.30,0.26,0.22,0.18]
curve_sun = [0.14,0.12,0.11,0.10,0.10,0.12,0.15,0.18,0.21,0.24,0.26,0.27,0.28,0.28,0.29,0.30,0.32,0.33,0.30,0.26,0.22,0.19,0.16,0.14]

def clamp(v, lo=0.02, hi=0.92): return max(lo, min(hi, v))

daily, heatmap = [], []
d = START
while d <= END:
    if d in BAD_DAYS:
        d += datetime.timedelta(days=1); continue
    dow = d.isoweekday()          # 1=Thứ hai (Python) ... 7=Chủ nhật
    cuoi_tuan = dow in (6, 7)
    curve = curve_wd if dow <= 5 else (curve_sat if dow == 6 else curve_sun)
    day_vals = [clamp(v + random.gauss(0, 0.015)) for v in curve]
    tac_tb = round(sum(day_vals) / 24, 3)
    peak_hours = list(range(7, 9)) + list(range(17, 19))
    tac_peak = round(sum(day_vals[h] for h in peak_hours) / len(peak_hours), 3)
    ti_le_tac = round(clamp(tac_peak / 4.2 + random.gauss(0, 0.008), 0.01, 0.4), 3)
    so_tuyen = int(6300 + random.gauss(0, 35))
    daily.append([d.isoformat(), str(cuoi_tuan).lower(), tac_tb, tac_peak, ti_le_tac, so_tuyen])

    bq_dow = dow % 7 + 1          # BigQuery DAYOFWEEK: 1=CN … 7=T7
    for gio, v in enumerate(day_vals):
        heatmap.append([bq_dow, ["CN","T2","T3","T4","T5","T6","T7"][bq_dow - 1], gio, round(v, 3)])
    d += datetime.timedelta(days=1)

with open(f"{OUT}/daily.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["date","cuoi_tuan","tac_tb","tac_cao_diem","ti_le_tac","so_tuyen"]); w.writerows(daily)

# ---------- 2. heatmap.csv ----------
agg = {}
for bq_dow, _, gio, v in heatmap:
    agg.setdefault((bq_dow, gio), []).append(v)
with open(f"{OUT}/heatmap.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["thu_so","thu","gio","tac_tb"])
    for (bq_dow, gio), vals in sorted(agg.items()):
        w.writerow([bq_dow, ["CN","T2","T3","T4","T5","T6","T7"][bq_dow - 1], gio, round(sum(vals)/len(vals), 3)])

# ---------- 3. top_duong.csv ----------
tops = [
    ("Giải Phóng","primary",0.612,2140),("Giới Vỵ","primary",0.594,1780),
    ("Nguyễn Trãi","primary",0.581,1980),("Nguyễn Văn Cừ","primary",0.567,1610),
    ("Đại Cồ Việt","primary",0.556,1720),("Xã Đàn","primary",0.549,1480),
    ("Trường Chinh","primary",0.541,2050),("Võ Chí Công","primary",0.533,1890),
    ("Nguyễn Chí Thanh","primary",0.527,1560),("Đê La Thành","secondary",0.511,1690),
    ("Láng","primary",0.503,1420),("Tây Sơn","primary",0.497,1380),
    ("Trần Phú","primary",0.489,1240),("Kim Liên","secondary",0.481,980),
    ("Minh Khai","primary",0.474,1130),("Tam Trinh","secondary",0.468,1050),
    ("Vĩnh Tuy","primary",0.461,970),("Thanh Xuân","primary",0.455,1200),
    ("Nguyễn Khang","secondary",0.449,860),("Lê Văn Lương","primary",0.444,1310),
    ("Hoàng Quốc Việt","primary",0.438,1090),("Cầu Giấy","primary",0.433,1020),
    ("Xuân Thủy","primary",0.427,890),("Phạm Hùng","primary",0.421,1170),
    ("Quang Trung","primary",0.416,940),("Trần Duy Hưng","primary",0.411,1010),
    ("Nguyễn Lương Bằng","primary",0.405,820),("Giảng Võ","primary",0.399,760),
    ("Điện Biên Phủ","primary",0.394,880),("Trần Khát Chan","primary",0.388,690),
    ("Bạch Mai","secondary",0.382,730),("Tô Hiến Thành","secondary",0.377,700),
    ("Hào Nam","secondary",0.371,580),("Chùa Bộc","secondary",0.366,610),
    ("Thái Hà","secondary",0.361,640),("Chùa Láng","secondary",0.356,590),
    ("Phố Huế","primary",0.351,670),("Hàng Bài","secondary",0.345,520),
    ("Tràng Thi","primary",0.34,610),("Kim Mã","primary",0.334,720),
]
with open(f"{OUT}/top_duong.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["ten_duong","loai_duong","tac_cao_diem","so_o"]); w.writerows(tops)

# ---------- 4. ban_do_cao_diem.csv ----------
# Hành lang demo quanh Hà Nội: (tên, toạ độ đầu, cuối, hệ số tắc sáng, chiều)
corridors = [
    ("Giải Phóng",        (20.9835,105.8465),(21.0045,105.8430), 1.25, 0.85),
    ("Đại Cồ Việt",       (21.0040,105.8430),(21.0155,105.8520), 1.15, 1.05),
    ("Giới Vỵ",           (20.9960,105.8520),(21.0150,105.8565), 1.10, 1.15),
    ("Nguyễn Trãi",       (21.0095,105.8265),(20.9750,105.7920), 1.20, 0.95),
    ("Xã Đàn",            (21.0105,105.8275),(21.0295,105.8215), 1.05, 1.15),
    ("Nguyễn Văn Cừ",     (21.0260,105.8580),(21.0475,105.8620), 1.15, 1.10),
    ("Võ Chí Công",       (21.0520,105.8610),(21.0830,105.8800), 1.00, 1.20),
    ("Lê Văn Lương",      (20.9940,105.8150),(20.9810,105.8010), 0.95, 1.25),
    ("Trần Duy Hưng",     (21.0055,105.8030),(20.9925,105.8095), 1.00, 1.20),
    ("Hoàng Quốc Việt",   (21.0310,105.8000),(21.0490,105.8055), 1.05, 1.10),
    ("Phạm Hùng",         (20.9965,105.7845),(21.0090,105.7830), 0.90, 1.20),
    ("Đê La Thành",       (21.0085,105.8115),(21.0320,105.8145), 1.10, 1.10),
]
rows_map = []
for name, (la1, lo1), (la2, lo2), ks, kc in corridors:
    n_seg = random.randint(6, 10)
    for i in range(n_seg):
        t0, t1 = i / n_seg, (i + 1) / n_seg
        pts = []
        for t in (t0, t0 + (t1 - t0) * 0.5, t1):
            la = la1 + (la2 - la1) * t + random.gauss(0, 0.0006)
            lo = lo1 + (lo2 - lo1) * t + random.gauss(0, 0.0006)
            pts.append((la, lo))
        wkt = "LINESTRING(" + ", ".join(f"{lo:.6f} {la:.6f}" for la, lo in pts) + ")"
        center_t = (t0 + t1) / 2
        # tắc mạnh hơn gần trung tâm vào sáng, gần rìa vào chiều (demo)
        vs = clamp(0.55 - 0.25 * center_t, 0.05, 0.9) * ks + random.gauss(0, 0.03)
        vc = clamp(0.32 + 0.28 * center_t, 0.05, 0.9) * kc + random.gauss(0, 0.03)
        rows_map.append([random.randint(100000, 999999), name, round(vs, 3), round(vc, 3), wkt])
with open(f"{OUT}/ban_do_cao_diem.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["osm_way_id","ten_duong","tac_sang","tac_chieu","wkt"]); w.writerows(rows_map)

# ---------- 5. so_sanh_nguon.csv ----------
with open(f"{OUT}/so_sanh_nguon.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["gio","tomtom","here_hieu_chinh","hop_nhat"])
    for gio, v in enumerate(curve_wd):
        tt = round(clamp(v + random.gauss(0, 0.01)), 3)
        hr = round(clamp(v * (1.03 if gio > 9 else 0.96) + random.gauss(0, 0.012)), 3)
        w.writerow([gio, tt, hr, round((tt + hr) / 2, 3)])

# ---------- 6. live.csv (demo) ----------
now = datetime.datetime.now().strftime("%d/%m %H:%M")
with open(f"{OUT}/live.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["osm_way_id","ten_duong","congestion","luc","wkt"])
    for name, (la1, lo1), (la2, lo2), *_ in corridors:
        for i in range(random.randint(2, 4)):
            t0 = random.random(); t1 = min(t0 + random.uniform(0.05, 0.15), 1)
            pts = [((la1 + (la2 - la1) * t) + random.gauss(0, 0.0006),
                    (lo1 + (lo2 - lo1) * t) + random.gauss(0, 0.0006))
                   for t in (t0, (t0 + t1) / 2, t1)]
            wkt = "LINESTRING(" + ", ".join(f"{lo:.6f} {la:.6f}" for la, lo in pts) + ")"
            w.writerow([random.randint(100000, 999999), name,
                        round(clamp(random.gauss(0.35, 0.2)), 3), now, wkt])

# ---------- _meta.json ----------
with open(f"{OUT}/_meta.json", "w") as f:
    json.dump({"demo": True,
               "note": "Dữ liệu mẫu do gen_demo_data.py tạo. Khi nối BigQuery thật: thay 5 file CSV theo README rồi xoá file này (hoặc đặt demo=false)."},
              f, ensure_ascii=False, indent=2)

print("Đã tạo dữ liệu demo trong dashboard/data/:")
for fn in sorted(os.listdir(OUT)):
    print(" -", fn)
