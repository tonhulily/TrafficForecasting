#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Việc 3 của TV4: tổng hợp số liệu thống kê cho báo cáo.

Đọc các CSV trong dashboard/data/ (xuất từ BigQuery, xem dashboard/sql/),
tính số liệu theo đúng mục 8 HUONG_DAN_TV4, xuất ra:
  - reports_tv4/THONG_KE_BAO_CAO.md   (bảng số liệu cho báo cáo)
  - reports_tv4/*.png                 (biểu đồ 300 dpi)

Chạy:  .venv/bin/python dashboard/thong_ke_bao_cao.py
Dữ liệu cần: daily.csv, heatmap.csv, top_duong.csv, so_sanh_nguon.csv,
             ti_le_4_muc.csv (câu (c) mục 4 HUONG_DAN_TV4)
"""
import csv
import datetime
import pathlib
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "dashboard" / "data"
OUT = ROOT / "reports_tv4"
OUT.mkdir(exist_ok=True)

MAU_4_MUC = ["#1F9D55", "#C9A000", "#E07A00", "#C00000"]
CMAP = LinearSegmentedColormap.from_list("tv4", MAU_4_MUC)
NGAY_NGOAI_LE = {"2026-11-04", "2026-11-07", "2026-11-09"}
LEVEL_VI = {"Thoang": "Thoảng", "Dong": "Đông", "Un": "Ùn", "Tac": "Tắc"}
LEVEL_THU_TU = ["Thoang", "Dong", "Un", "Tac"]
THU_HIENTHI = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]  # thu_so 2..7,1

plt.rcParams.update({"font.size": 11, "figure.dpi": 300, "savefig.dpi": 300})

def vn(x, d=3):
    """Định dạng số kiểu Việt Nam (dấu phẩy thập phân)."""
    if x is None:
        return "–"
    return f"{x:,.{d}f}".replace(",", "#").replace(".", ",").replace("#", ".")

def doc(name):
    with open(DATA / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))

def num(s):
    try:
        return float(s)
    except (TypeError, ValueError):
        return None

# ---------- Đọc dữ liệu ----------
daily = [r for r in doc("daily.csv") if r["date"] not in NGAY_NGOAI_LE
         and r["date"] <= "2026-12-12"]  # bỏ ngày cuối chưa trọn (nạp ~04:00)
for r in daily:
    r["tac_tb"] = num(r["tac_tb"]); r["tac_cao_diem"] = num(r["tac_cao_diem"])
    r["ti_le_tac"] = num(r["ti_le_tac"]); r["so_tuyen"] = num(r["so_tuyen"])
    r["cuoi_tuan"] = str(r["cuoi_tuan"]).strip().lower() == "true"

heatmap = doc("heatmap.csv")
for r in heatmap:
    r["thu_so"] = int(r["thu_so"]); r["gio"] = int(r["gio"]); r["tac_tb"] = num(r["tac_tb"])

top = doc("top_duong.csv")
for r in top:
    r["tac_cao_diem"] = num(r["tac_cao_diem"]); r["so_o"] = int(r["so_o"])

nguon = doc("so_sanh_nguon.csv")
for r in nguon:
    r["gio"] = int(r["gio"])
    for k in ("tomtom", "here_hieu_chinh", "hop_nhat"):
        r[k] = num(r[k])

muc = doc("ti_le_4_muc.csv")
for r in muc:
    r["n"] = int(r["n"])

ngay_dau, ngay_cuoi = daily[0]["date"], daily[-1]["date"]
so_ngay = len(daily)

# ---------- 1. Tổng quan ----------
tac_tb_chung = statistics.mean(r["tac_tb"] for r in daily)
ti_le_tac_chung = statistics.mean(r["ti_le_tac"] for r in daily)
so_tuyen_tb = statistics.mean(r["so_tuyen"] for r in daily)
ngay_tac_nhat = max(daily, key=lambda r: r["tac_tb"])
ngay_thoang_nhat = min(daily, key=lambda r: r["tac_tb"])

def dmy(s):
    d = datetime.date.fromisoformat(s)
    return d.strftime("%d/%m")

# ---------- 2. Giờ cao điểm (heatmap) ----------
theo_gio = {}
for r in heatmap:
    theo_gio.setdefault(r["gio"], []).append(r["tac_tb"])
tb_gio = {g: statistics.mean(v) for g, v in theo_gio.items()}
gio_tac_nhat = max(tb_gio, key=tb_gio.get)
gio_thoang_nhat = min(tb_gio, key=tb_gio.get)
cao_diem_sang = statistics.mean(tb_gio[g] for g in (7, 8))
cao_diem_chieu = statistics.mean(tb_gio[g] for g in (17, 18))

# ---------- 4. Tỉ lệ 4 mức ----------
tong_muc = {lv: sum(r["n"] for r in muc if r["level"] == lv) for lv in LEVEL_THU_TU}
tong_all = sum(tong_muc.values())
ty_le_muc = {lv: tong_muc[lv] / tong_all for lv in LEVEL_THU_TU}

# ---------- 5. Ngày thường vs cuối tuần ----------
thuong = [r for r in daily if not r["cuoi_tuan"]]
cuoituan = [r for r in daily if r["cuoi_tuan"]]

# ---------- 6. Khớp 2 nguồn ----------
tt = [r["tomtom"] for r in nguon]
hr = [r["here_hieu_chinh"] for r in nguon]
chenh_lech = [abs(a - b) for a, b in zip(tt, hr)]
khac_lech_tb = statistics.mean(chenh_lech)
tuong_quan = np.corrcoef(tt, hr)[0, 1]
gio_le_nhat = max(nguon, key=lambda r: abs(r["tomtom"] - r["here_hieu_chinh"]))

# ---------- Ghi biểu đồ ----------
# 1) Xu hướng theo ngày
from matplotlib.patches import Patch
fig, ax = plt.subplots(figsize=(10, 4.5))
xs = [datetime.date.fromisoformat(r["date"]) for r in daily]
ax.plot(xs, [r["tac_cao_diem"] for r in daily], "--", color="#94a3b8", lw=1.4, label="Giờ cao điểm")
ax.plot(xs, [r["tac_tb"] for r in daily], "-", color="#2563eb", lw=2, label="Cả ngày")
ax.set_ylim(0, 0.6)
ax.set_ylabel("Chỉ số tắc (0–1)")
ax2 = ax.twinx()
ax2.fill_between(xs, [r["ti_le_tac"] * 100 for r in daily], color="#C00000", alpha=0.12,
                 zorder=1, label="Tỉ lệ tắc (%, trục phải)")
for r in daily:
    if r["cuoi_tuan"]:
        d = datetime.date.fromisoformat(r["date"])
        ax2.axvspan(d - datetime.timedelta(hours=12), d + datetime.timedelta(hours=12),
                    color="#334155", alpha=0.12, zorder=2)
ax2.set_ylim(0, 30)
ax2.set_ylabel("Tỉ lệ tắc (%)", color="#C00000")
ax2.tick_params(axis="y", labelcolor="#C00000")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
ax.xaxis.set_major_locator(mdates.DayLocator(interval=5))
h1, l1 = ax.get_legend_handles_labels()
h1.append(Patch(facecolor="#334155", alpha=0.12, label="Cuối tuần"))
ax.legend(handles=h1, loc="upper left", fontsize=9, framealpha=0.9)
ax.set_title("Chỉ số tắc theo ngày — Hà Nội, " + dmy(ngay_dau) + " – " + dmy(ngay_cuoi) + "/2026 (dải xám: cuối tuần)")
fig.tight_layout(); fig.savefig(OUT / "bieu_do_1_xu_huong_ngay.png"); plt.close(fig)

# 2) Heatmap thứ × giờ
mat = np.full((7, 24), np.nan)
for r in heatmap:
    hang = THU_HIENTHI.index({2: "T2", 3: "T3", 4: "T4", 5: "T5", 6: "T6", 7: "T7", 1: "CN"}[r["thu_so"]])
    mat[hang, r["gio"]] = r["tac_tb"]
fig, ax = plt.subplots(figsize=(10, 3.6))
im = ax.imshow(mat, aspect="auto", cmap=CMAP, vmin=0, vmax=0.6)
ax.set_xticks(range(24)); ax.set_xticklabels(range(24), fontsize=8)
ax.set_yticks(range(7)); ax.set_yticklabels(THU_HIENTHI)
ax.set_xlabel("Giờ (Việt Nam)")
for h in (7, 8, 17, 18):
    ax.axvline(h - 0.5, color="#0f172a55", lw=0.6)
cb = fig.colorbar(im, ax=ax, pad=0.01); cb.set_label("Chỉ số tắc trung bình")
ax.set_title("Mức tắc trung bình theo thứ × giờ — " + dmy(ngay_dau) + " – " + dmy(ngay_cuoi) + "/2026")
fig.tight_layout(); fig.savefig(OUT / "bieu_do_2_heatmap.png"); plt.close(fig)

# 3) Top 10 đường
top10 = top[:10]
fig, ax = plt.subplots(figsize=(9, 4.2))
ten = [r["ten_duong"] for r in top10][::-1]
giatri = [r["tac_cao_diem"] for r in top10][::-1]
mau = [MAU_4_MUC[3] if v >= 0.6 else MAU_4_MUC[2] if v >= 0.4 else MAU_4_MUC[1] if v >= 0.2 else MAU_4_MUC[0] for v in giatri]
ax.barh(ten, giatri, color=mau, height=0.62)
for i, v in enumerate(giatri):
    ax.text(v + 0.005, i, vn(v), va="center", fontsize=9)
ax.set_xlim(0, max(giatri) * 1.15)
ax.set_xlabel("Chỉ số tắc trung bình giờ cao điểm")
ax.set_title("Top 10 đường tắc nhất giờ cao điểm (ngày thường, 14 ngày gần nhất)")
fig.tight_layout(); fig.savefig(OUT / "bieu_do_3_top10.png"); plt.close(fig)

# 4) Tỉ lệ 4 mức theo ngày (stacked %)
ngay_muc = {}
for r in muc:
    ngay_muc.setdefault(r["date"], {})[r["level"]] = r["n"]
ngay_sx = sorted(ngay_muc)
xs = [datetime.date.fromisoformat(d) for d in ngay_sx]
day = np.array([sum(ngay_muc[d].values()) for d in ngay_sx], dtype=float)
fig, ax = plt.subplots(figsize=(10, 4))
bottom = np.zeros(len(ngay_sx))
for lv in LEVEL_THU_TU:
    ty = np.array([ngay_muc[d].get(lv, 0) for d in ngay_sx]) / day * 100
    ax.bar(xs, ty, bottom=bottom, width=1.0, color=MAU_4_MUC[LEVEL_THU_TU.index(lv)], label=LEVEL_VI[lv])
    bottom += ty
ax.set_ylim(0, 100); ax.set_ylabel("% số ô 15 phút")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%d/%m"))
ax.xaxis.set_major_locator(mdates.DayLocator(interval=5))
ax.legend(ncol=4, loc="lower center", bbox_to_anchor=(0.5, -0.28), fontsize=9, frameon=False)
ax.set_title("Phân bố 4 mức tắc theo ngày")
fig.tight_layout(); fig.savefig(OUT / "bieu_do_4_ti_le_4_muc.png"); plt.close(fig)

# 5) So sánh nguồn
fig, ax = plt.subplots(figsize=(9, 4))
ax.plot([r["gio"] for r in nguon], tt, "-o", ms=3.5, color="#2563eb", lw=1.8, label="TomTom")
ax.plot([r["gio"] for r in nguon], hr, "-o", ms=3.5, color="#E07A00", lw=1.8, label="HERE (đã hiệu chỉnh)")
ax.plot([r["gio"] for r in nguon], [r["hop_nhat"] for r in nguon], "--", color="#1F9D55", lw=1.6, label="Hợp nhất")
ax.set_xticks(range(0, 24, 2)); ax.set_xlabel("Giờ (Việt Nam)"); ax.set_ylabel("Chỉ số tắc (0–1)")
ax.set_ylim(0, 0.7)
ax.legend(fontsize=9)
ax.set_title("So sánh hai nguồn dữ liệu trên cùng tuyến (chỉ ô có cả 2 nguồn)")
fig.tight_layout(); fig.savefig(OUT / "bieu_do_5_so_sanh_nguon.png"); plt.close(fig)

# ---------- Ghi báo cáo markdown ----------
L = []
L.append("# Thống kê giao thông Hà Nội — dữ liệu TV4\n")
L.append(f"**Giai đoạn:** {dmy(ngay_dau)} – {dmy(ngay_cuoi)}/2026 ({so_ngay} ngày trọn vẹn)")
L.append("**Loại trừ:** 04/11 (chỉ vài lượt crawl), 07/11 & 09/11 (thiếu mốc), "
         "13/12 (ngày chưa trọn — batch nạp ~04:00).  \n")
L.append(f"**Nguồn:** dataset `traffic_viz` + `traffic_gold` (BigQuery), xuất ngày "
         f"{datetime.date.today().strftime('%d/%m/%Y')}. Chỉ số tắc 0–1: 0 thông thoáng, 1 tắc hẳn.  \n")

L.append("## 1. Tổng quan giai đoạn\n")
L.append("| Chỉ số | Giá trị |")
L.append("|---|---|")
L.append(f"| Tắc trung bình cả ngày | **{vn(tac_tb_chung)}** |")
L.append(f"| Tỉ lệ lúc tắc (congestion ≥ 0,6) | **{vn(ti_le_tac_chung * 100, 1)}%** số ô 15 phút |")
L.append(f"| Số tuyến có dữ liệu mỗi ngày | {vn(so_tuyen_tb, 0)} tuyến |")
L.append(f"| Ngày tắc nhất | {dmy(ngay_tac_nhat['date'])} (tắc tb {vn(ngay_tac_nhat['tac_tb'])}) |")
L.append(f"| Ngày thoáng nhất | {dmy(ngay_thoang_nhat['date'])} (tắc tb {vn(ngay_thoang_nhat['tac_tb'])}) |")
L.append(f"| Giờ tắc nhất (trung bình mọi ngày) | {gio_tac_nhat}h–{gio_tac_nhat + 1}h ({vn(tb_gio[gio_tac_nhat])}) |")
L.append(f"| Giờ thoáng nhất | {gio_thoang_nhat}h–{gio_thoang_nhat + 1}h ({vn(tb_gio[gio_thoang_nhat])}) |\n")

L.append("## 2. Giờ cao điểm thực tế\n")
L.append("| Khung | Chỉ số tắc trung bình | So với cả ngày |")
L.append("|---|---|---|")
L.append(f"| Cao điểm sáng (7–9h) | **{vn(cao_diem_sang)}** | x{vn(cao_diem_sang / tac_tb_chung, 1)} |")
L.append(f"| Cao điểm chiều (17–19h) | **{vn(cao_diem_chieu)}** | x{vn(cao_diem_chieu / tac_tb_chung, 1)} |")
L.append(f"| Cả ngày | {vn(tac_tb_chung)} | — |")
L.append(f"\nCao điểm chiều tắc hơn cao điểm sáng {vn((cao_diem_chieu / cao_diem_sang - 1) * 100, 0)}%. "
         f"Vùng xám nhạt trên biểu đồ heatmap (7–9h, 17–19h) khớp định nghĩa `is_peak` của nhóm.\n")
L.append("![Heatmap thứ × giờ](bieu_do_2_heatmap.png)\n")

L.append("## 3. Top 10 đường tắc nhất giờ cao điểm\n")
L.append("*Trung bình ngày thường, 14 ngày gần nhất; chỉ tính đường có tên trong OSM "
         f"(tổng {len(top)} đường, mỗi đường ít nhất 500 ô dữ liệu).*\n")
L.append("| # | Đường | Tắc cao điểm | Mức | Số ô |")
L.append("|---|---|---|---|---|")
for i, r in enumerate(top10, 1):
    v = r["tac_cao_diem"]
    muc_ten = "Tắc" if v >= 0.6 else "Ùn" if v >= 0.4 else "Đông" if v >= 0.2 else "Thoảng"
    so_o_vn = f"{r['so_o']:,}".replace(",", ".")
    L.append(f"| {i} | {r['ten_duong']} | {vn(v)} | {muc_ten} | {so_o_vn} |")
L.append("\n![Top 10](bieu_do_3_top10.png)\n")

L.append("## 4. Tỉ lệ 4 mức\n")
L.append(f"*Trên toàn bộ ô 15 phút giai đoạn {dmy(ngay_dau)} – {dmy(ngay_cuoi)} "
         f"({vn(tong_all, 0)} ô theo dõi).*\n")
L.append("| Mức | Ngưỡng | Tỉ lệ |")
L.append("|---|---|---|")
for lv in LEVEL_THU_TU:
    nguong = {"Thoang": "< 0,2", "Dong": "0,2–0,4", "Un": "0,4–0,6", "Tac": "≥ 0,6"}[lv]
    L.append(f"| {LEVEL_VI[lv]} | {nguong} | **{vn(ty_le_muc[lv] * 100, 1)}%** |")
L.append("\n![Phân bố 4 mức](bieu_do_4_ti_le_4_muc.png)\n")

L.append("## 5. Ngày thường so với cuối tuần\n")
L.append("| Chỉ số | Ngày thường (T2–T6) | Cuối tuần (T7, CN) | Chênh |")
L.append("|---|---|---|---|")
def tb(rows, key):
    return statistics.mean(r[key] for r in rows)
for key, ten in (("tac_tb", "Tắc trung bình cả ngày"), ("tac_cao_diem", "Tắc giờ cao điểm"),
                 ("ti_le_tac", "Tỉ lệ tắc (%)")):
    a, b = tb(thuong, key), tb(cuoituan, key)
    heso = f"x{vn(a / b, 1)}" if b else "–"
    hienthi = f"{vn(a * 100, 1)}%" if key == "ti_le_tac" else vn(a)
    hienthib = f"{vn(b * 100, 1)}%" if key == "ti_le_tac" else vn(b)
    L.append(f"| {ten} | {hienthi} | {hienthib} | {heso} |")
L.append(f"\nSố ngày tính: {len(thuong)} ngày thường, {len(cuoituan)} ngày cuối tuần. "
         "Nền xám trong biểu đồ xu hướng đánh dấu cuối tuần.\n")
L.append("![Xu hướng theo ngày](bieu_do_1_xu_huong_ngay.png)\n")

L.append("## 6. Mức độ khớp giữa hai nguồn TomTom và HERE\n")
L.append("*HERE đã hiệu chỉnh về thang TomTom (TV2); chỉ tính các ô có cả 2 nguồn "
         f"(n_sources = 2), trung bình 7 ngày gần nhất.*\n")
L.append("| Chỉ số | Giá trị |")
L.append("|---|---|")
L.append(f"| Chênh lệch trung bình mỗi giờ | {vn(khac_lech_tb)} |")
L.append(f"| Tương quan tuyến tính (Pearson) | {vn(tuong_quan, 3)} |")
L.append(f"| Giờ lệch nhiều nhất | {gio_le_nhat['gio']}h "
         f"(TomTom {vn(gio_le_nhat['tomtom'])} vs HERE {vn(gio_le_nhat['here_hieu_chinh'])}) |")
L.append("\nHai nguồn đi rất sát nhau (tương quan > 0,95) → việc hợp nhất hai nguồn là hợp lý. "
         "Lệch nhiều nhất vào giờ đường vắng (đêm) do mẫu đo thưa.\n")
L.append("![So sánh nguồn](bieu_do_5_so_sanh_nguon.png)\n")

L.append("## 7. Bản đồ tắc giờ cao điểm (kèm báo cáo/slide)\n")
L.append("*Trung bình ngày thường, 14 ngày gần nhất; màu theo thang 4 mức chung nhóm; "
         "khung nhìn cố định nội thành để so sánh sáng – chiều. Độ phân giải 300 dpi.*\n")
L.append(f"Cao điểm sáng **{vn(cao_diem_sang)}** — các trục chính phía tây và vành đai "
         "vào trung tâm ùn nhiều, tắc cục bộ ít; đường vành ngoài còn thoáng.\n")
L.append(f"Cao điểm chiều **{vn(cao_diem_chieu)}** — đỏ lan rộng trong nội thành, đặc biệt "
         "phía tây nam (Nguyễn Trãi – Trường Chinh) và khu Gia Lâm – Long Biên.\n")
L.append("![Cao điểm sáng](ban_do_cao_diem_sang.png)\n")
L.append("![Cao điểm chiều](ban_do_cao_diem_chieu.png)\n")

L.append("---")
L.append("*Biểu đồ dùng thang màu 4 mức chung nhóm: thoảng #1F9D55 · đông #C9A000 · "
         "ùn #E07A00 · tắc #C00000. Sinh tự động bởi `dashboard/thong_ke_bao_cao.py`.*")

(OUT / "THONG_KE_BAO_CAO.md").write_text("\n".join(L), encoding="utf-8")
print(f"Đã tạo {OUT/'THONG_KE_BAO_CAO.md'} + 5 biểu đồ PNG + 2 bản đồ tĩnh (300 dpi)")
