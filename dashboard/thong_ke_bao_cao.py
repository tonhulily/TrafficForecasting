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
LEVEL_VI = {"Thoang": "Thoáng", "Dong": "Đông", "Un": "Ùn", "Tac": "Tắc"}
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
# Ngày hôm nay theo giờ Việt Nam. Batch nạp dữ liệu lúc 07:00 nên chỉ các ngày
# TRƯỚC hôm nay là trọn vẹn — tự suy ra từ ngày hiện tại, không ghi cứng ngày nào.
hom_nay = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7))).date().isoformat()
daily = [r for r in doc("daily.csv") if r["date"] not in NGAY_NGOAI_LE
         and r["date"] < hom_nay        # bỏ hôm nay (chưa trọn — chỉ có dữ liệu ban đêm)
         and num(r["tac_tb"]) is not None]  # bỏ dòng không dùng được (CSV cũ có ngày dở dang)
for r in daily:
    r["tac_tb"] = num(r["tac_tb"]); r["tac_cao_diem"] = num(r["tac_cao_diem"])
    r["ti_le_tac"] = num(r["ti_le_tac"]); r["so_tuyen"] = num(r["so_tuyen"])
    r["cuoi_tuan"] = str(r["cuoi_tuan"]).strip().lower() == "true"

# Ngày thiếu số giờ cao điểm = ngày chưa trọn (chỉ có dữ liệu ban đêm, CSV cũ).
# Bỏ nếu đa số ngày còn lại đều đủ (đủ ngày trọn để so sánh).
du_tron = [r for r in daily if r["tac_cao_diem"] is not None]
if len(du_tron) >= 3 and len(du_tron) >= len(daily) / 2:
    daily = du_tron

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

# Bản đồ cao điểm (14 ngày gần nhất, ngày thường) — dùng cho mục 7 của báo cáo
try:
    ban_do = doc("ban_do_cao_diem.csv")
except FileNotFoundError:
    ban_do = []
for r in ban_do:
    r["tac_sang"] = num(r["tac_sang"]); r["tac_chieu"] = num(r["tac_chieu"])

# Khớp 2 nguồn TỪNG Ô 5 phút (sql/08_khop_2_nguon.sql) — có thì dùng, không có thì báo thiếu
try:
    khop = doc("khop_2_nguon.csv")
except FileNotFoundError:
    khop = []

def khop_gia_tri(khung, key):
    for r in khop:
        if (r.get("khung") or "").strip() == khung:
            return num(r[key])
    return None

ngay_dau, ngay_cuoi = daily[0]["date"], daily[-1]["date"]
so_ngay = len(daily)
NAM = ngay_cuoi[:4]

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
# LƯU Ý: nguon.csv là 24 số TRUNG BÌNH THEO GIỜ — tương quan trên đó cao giả
# (trung bình làm mượt). Số đúng để báo cáo là tương quan TỪNG Ô 5 phút (khop_2_nguon.csv).
tt = [r["tomtom"] for r in nguon]
hr = [r["here_hieu_chinh"] for r in nguon]
khac_lech_gio = statistics.mean(abs(a - b) for a, b in zip(tt, hr))
tuong_quan_gio = np.corrcoef(tt, hr)[0, 1]
gio_le_nhat = max(nguon, key=lambda r: abs(r["tomtom"] - r["here_hieu_chinh"]))
# Hiện tượng ban đêm (0–5h) theo trung bình theo giờ — chỉ nêu, không gán nguyên nhân
dem = [r for r in nguon if r["gio"] <= 5]
here_dem = statistics.mean(r["here_hieu_chinh"] for r in dem)
tomtom_dem = statistics.mean(r["tomtom"] for r in dem)

tuong_quan_o = khop_gia_tri("", "tuong_quan")
lech_o = khop_gia_tri("", "lech_tb")
tuong_quan_o_ngay = khop_gia_tri("Ngay 6-23h", "tuong_quan")
tuong_quan_o_dem = khop_gia_tri("Dem 0-5h", "tuong_quan")

# ---------- 7. Số liệu bản đồ cao điểm (14 ngày gần nhất, ngày thường) ----------
sang_ban_do = [r["tac_sang"] for r in ban_do if r["tac_sang"] is not None]
chieu_ban_do = [r["tac_chieu"] for r in ban_do if r["tac_chieu"] is not None]
sang_ban_do_tb = statistics.mean(sang_ban_do) if sang_ban_do else None
chieu_ban_do_tb = statistics.mean(chieu_ban_do) if chieu_ban_do else None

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
ax.set_title("Chỉ số tắc theo ngày — Hà Nội, " + dmy(ngay_dau) + " – " + dmy(ngay_cuoi) + "/" + NAM + " (dải xám: cuối tuần)")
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
ax.set_title("Mức tắc trung bình theo thứ × giờ — " + dmy(ngay_dau) + " – " + dmy(ngay_cuoi) + "/" + NAM)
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
L.append(f"**Giai đoạn:** {dmy(ngay_dau)} – {dmy(ngay_cuoi)}/{NAM} ({so_ngay} ngày trọn vẹn)")
L.append(f"**Loại trừ:** 04/11 (chỉ vài lượt crawl), 07/11 & 09/11 (thiếu mốc) — loại thủ công; "
         f"hôm nay {dmy(hom_nay)} (chưa trọn — chỉ có dữ liệu ban đêm, lọc tự động).  \n")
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
         "Lưu ý: khung 7–9h và 17–19h là khung riêng của bảng này; định nghĩa `is_peak` "
         "dùng cho các số liệu khác của nhóm là 06:30–09:30 và 16:30–19:30.\n")
L.append("![Heatmap thứ × giờ](bieu_do_2_heatmap.png)\n")

L.append("## 3. Top 10 đường tắc nhất giờ cao điểm\n")
L.append("*Trung bình ngày thường, 14 ngày gần nhất; chỉ tính đường có tên trong OSM "
         f"(tổng {len(top)} đường, mỗi đường ít nhất 500 ô dữ liệu).*\n")
L.append("| # | Đường | Tắc cao điểm | Mức | Số ô |")
L.append("|---|---|---|---|---|")
for i, r in enumerate(top10, 1):
    v = r["tac_cao_diem"]
    muc_ten = "Tắc" if v >= 0.6 else "Ùn" if v >= 0.4 else "Đông" if v >= 0.2 else "Thoáng"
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
    hop = [r[key] for r in rows if r[key] is not None]
    return statistics.mean(hop) if hop else None
for key, ten in (("tac_tb", "Tắc trung bình cả ngày"), ("tac_cao_diem", "Tắc giờ cao điểm"),
                 ("ti_le_tac", "Tỉ lệ tắc (%)")):
    a, b = tb(thuong, key), tb(cuoituan, key)
    heso = f"x{vn(a / b, 1)}" if (a is not None and b is not None and b) else "–"
    hienthi = f"{vn(a * 100, 1)}%" if key == "ti_le_tac" else vn(a)
    hienthib = f"{vn(b * 100, 1)}%" if key == "ti_le_tac" else vn(b)
    L.append(f"| {ten} | {hienthi} | {hienthib} | {heso} |")
L.append(f"\nSố ngày tính: {len(thuong)} ngày thường, {len(cuoituan)} ngày cuối tuần. "
         "Nền xám trong biểu đồ xu hướng đánh dấu cuối tuần.\n")
L.append("![Xu hướng theo ngày](bieu_do_1_xu_huong_ngay.png)\n")

L.append("## 6. Mức độ khớp giữa hai nguồn TomTom và HERE\n")
L.append("*HERE đã hiệu chỉnh về thang TomTom (TV2); chỉ tính các ô có cả 2 nguồn "
         f"(n_sources = 2), 7 ngày gần nhất.*\n")
if tuong_quan_o is not None:
    L.append("| Chỉ số | Giá trị |")
    L.append("|---|---|")
    L.append(f"| Tương quan **từng ô** 5 phút | **{vn(tuong_quan_o)}** |")
    L.append(f"| — ban ngày (6–23h) | {vn(tuong_quan_o_ngay)} |")
    L.append(f"| — ban đêm (0–5h) | {vn(tuong_quan_o_dem)} |")
    L.append(f"| Lệch trung bình từng ô | {vn(lech_o)} |")
    L.append(f"| Tương quan của 24 số trung bình theo giờ | {vn(tuong_quan_gio)} "
             "*(tham khảo — trung bình theo giờ làm mượt nên cao hơn thực tế)* |")
    L.append(f"| Chênh lệch trung bình (tính theo giờ) | {vn(khac_lech_gio)} |")
    L.append(f"| Giờ lệch nhiều nhất (theo giờ) | {gio_le_nhat['gio']}h "
             f"(TomTom {vn(gio_le_nhat['tomtom'])} vs HERE {vn(gio_le_nhat['here_hieu_chinh'])}) |")
    L.append(f"\nỞ mức **từng ô**, hai nguồn chỉ khớp ở mức vừa phải (tương quan ≈ {vn(tuong_quan_o, 2)}, "
             f"lệch trung bình {vn(lech_o)}), thấp nhất ban đêm ({vn(tuong_quan_o_dem, 2)}). "
             f"Hiện tượng quan sát được: ban đêm HERE báo trung bình {vn(here_dem)} "
             f"trong khi TomTom gần như bằng 0 ({vn(tomtom_dem)}) — hai nguồn đo khác nhau rõ nhất "
             "vào giờ đường vắng; báo cáo này chỉ nêu hiện tượng, chưa kết luận nguyên nhân. "
             "Khi xem trung bình theo giờ, hai đường rất sát nhau (biểu đồ dưới) vì trung bình đã làm mượt khác biệt từng ô.\n")
else:
    L.append("| Chỉ số | Giá trị |")
    L.append("|---|---|")
    L.append(f"| Chênh lệch trung bình (tính theo giờ) | {vn(khac_lech_gio)} |")
    L.append(f"| Tương quan của 24 số trung bình theo giờ | {vn(tuong_quan_gio)} "
             "*(chỉ mang tham khảo — trung bình theo giờ làm mượt, không phản ánh mức khớp từng ô)* |")
    L.append(f"| Giờ lệch nhiều nhất (theo giờ) | {gio_le_nhat['gio']}h "
             f"(TomTom {vn(gio_le_nhat['tomtom'])} vs HERE {vn(gio_le_nhat['here_hieu_chinh'])}) |")
    L.append(f"\n⚠️ *Chưa có `data/khop_2_nguon.csv` — chạy `sql/08_khop_2_nguon.sql` rồi lưu CSV "
             f"vào `dashboard/data/` để có số tương quan từng ô (thước đo đúng; ở mức từng ô "
             f"tương quan thấp hơn nhiều so với {vn(tuong_quan_gio)} theo giờ).*\n")
L.append("![So sánh nguồn](bieu_do_5_so_sanh_nguon.png)\n")

L.append("## 7. Bản đồ tắc giờ cao điểm (kèm báo cáo/slide)\n")
L.append("*Trung bình ngày thường, 14 ngày gần nhất; màu theo thang 4 mức chung nhóm; "
         "khung nhìn cố định nội thành để so sánh sáng – chiều. Độ phân giải 300 dpi.*\n")
L.append(f"Cao điểm sáng **{vn(sang_ban_do_tb)}** — các trục chính phía tây và vành đai "
         "vào trung tâm ùn nhiều, tắc cục bộ ít; đường vành ngoài còn thoáng.\n")
L.append(f"Cao điểm chiều **{vn(chieu_ban_do_tb)}** — đỏ lan rộng trong nội thành, đặc biệt "
         "phía tây nam (Nguyễn Trãi – Trường Chinh) và khu Gia Lâm – Long Biên.\n")
L.append("![Cao điểm sáng](ban_do_cao_diem_sang.png)\n")
L.append("![Cao điểm chiều](ban_do_cao_diem_chieu.png)\n")

L.append("---")
L.append("*Biểu đồ dùng thang màu 4 mức chung nhóm: thoáng #1F9D55 · đông #C9A000 · "
         "ùn #E07A00 · tắc #C00000. Sinh tự động bởi `dashboard/thong_ke_bao_cao.py`.*")

(OUT / "THONG_KE_BAO_CAO.md").write_text("\n".join(L), encoding="utf-8")
print(f"Đã tạo {OUT/'THONG_KE_BAO_CAO.md'} + 5 biểu đồ PNG + 2 bản đồ tĩnh (300 dpi)")
