#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Sinh dữ liệu MẪU cho trang 7 "Dự báo" của dashboard TV4.

Trang 7 dựng sườn trước, không chờ TV1: file mẫu dùng đúng các cột mà
kết quả thật từ traffic_forecast.predictions sẽ có (xem sql/09_du_bao.sql):
    ten_duong, ngay, gio, horizon_min, thuc_te, du_bao

Đường cong thực tế lấy từ heatmap.csv (trung bình theo thứ × giờ, dữ liệu
thật của nhóm) cộng yếu tố ngẫu nhiên theo đường/ngày để giống thực tế.
Giá trị "du_bao" mô phỏng một mô hình tốt hơn hơi chút so với cách đoán
"giữ nguyên giá trị gần nhất".

Chạy:  .venv/bin/python dashboard/gen_du_bao_mau.py
Xuất:  dashboard/data/du_bao.csv

KHI TV1 XONG: chạy export_bigquery.py --dubao để thay bằng dự báo thật,
rồi xoá nhãn "Dữ liệu mẫu" ở dashboard/index.html (id="dubao-badge").
"""
import csv
import datetime
import pathlib
import random

ROOT = pathlib.Path(__file__).resolve().parent
DATA = ROOT / "data"

DUONG = ["Giải Phóng", "Nguyễn Trãi", "Tây Sơn", "Trường Chinh", "Võ Chí Công", "Đường Láng"]
SO_NGAY = 7
TAMS = (15, 30, 60)  # tầm dự báo, phút

rng = random.Random(20261220)

# Yếu tố theo đường: hệ số mức tắc và độ "nhọn" giờ cao điểm
FACTOR = {d: (rng.uniform(0.75, 1.25), rng.uniform(0.85, 1.25)) for d in DUONG}

def doc_heatmap():
    """Đường cong trung bình theo thứ (thu_so 1=CN..7=T7): {thu_so: {gio: giá trị}}."""
    theo = {}
    try:
        with open(DATA / "heatmap.csv", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                theo.setdefault(int(r["thu_so"]), {})[int(r["gio"])] = float(r["tac_tb"])
    except FileNotFoundError:
        pass
    if not theo:  # dự phòng nếu chưa có heatmap.csv
        mac_dinh = {0: 0.10, 1: 0.08, 2: 0.07, 3: 0.08, 4: 0.10, 5: 0.16, 6: 0.30, 7: 0.44,
                    8: 0.40, 9: 0.30, 10: 0.24, 11: 0.26, 12: 0.28, 13: 0.26, 14: 0.24,
                    15: 0.27, 16: 0.34, 17: 0.48, 18: 0.45, 19: 0.33, 20: 0.24, 21: 0.18,
                    22: 0.14, 23: 0.11}
        for thu in range(1, 8):
            he = 1.15 if thu in (1, 7) else 1.0  # cuối tuần nhẹ hơn giờ cao điểm
            theo[thu] = {g: round(v * (1.0 if g in (7, 8, 17, 18) else 1.0) *
                                  (he if v > 0.3 else 1.0), 3) for g, v in mac_dinh.items()}
    return theo

def noi_suyen(curve, gio, phut):
    """Nội suy tuyến tính giữa các mốc giờ tròn của đường cong."""
    a = curve[gio]
    b = curve[(gio + 1) % 24]
    return a + (b - a) * (phut / 60.0)

def main():
    theo = doc_heatmap()
    hom_nay = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=7))).date()
    days = [hom_nay - datetime.timedelta(days=k) for k in range(SO_NGAY, 0, -1)]

    # Thực tế 15 phút: đường cong theo thứ × hệ số đường × dao động ngày/ô
    thuc_te = {}  # (duong, ngay, slot_idx) -> giá trị
    for ngay in days:
        curve = theo[ngay.isoweekday()]
        dao_ngay = rng.uniform(0.9, 1.1)
        for d in DUONG:
            he_so, nhon = FACTOR[d]
            for slot in range(96):
                gio, phut = divmod(slot * 15, 60)
                v = noi_suyen(curve, gio, phut)
                if v > 0.25:  # phóng đại đỉnh cho đường hay tắc
                    v *= nhon
                v *= he_so * dao_ngay * rng.uniform(0.93, 1.07)
                thuc_te[(d, ngay, slot)] = round(min(max(v, 0.01), 0.95), 3)

    rows = []
    for ngay in days:
        for d in DUONG:
            for slot in range(96):
                gio, phut = divmod(slot * 15, 60)
                base = {"ten_duong": d, "ngay": ngay.isoformat(),
                        "gio": f"{gio:02d}:{phut:02d}",
                        "thuc_te": thuc_te[(d, ngay, slot)]}
                for tam in TAMS:
                    buoc = tam // 15
                    if slot < buoc:  # bỏ mốc sát nửa đêm (không có mốc trước đó trong ngày)
                        continue
                    gan_nhat = thuc_te[(d, ngay, slot - buoc)]  # cách đoán "giữ nguyên"
                    hien_tai = base["thuc_te"]
                    w = {15: 0.92, 30: 0.72, 60: 0.50}[tam]  # mô hình tin mốc cũ càng ít khi càng xa
                    du_bao = w * gan_nhat + (1 - w) * hien_tai + rng.uniform(-0.008, 0.008)
                    rows.append({**base, "horizon_min": tam,
                                 "du_bao": round(min(max(du_bao, 0.0), 1.0), 3)})
    rows.sort(key=lambda r: (r["ngay"], r["gio"], r["ten_duong"], r["horizon_min"]))

    with open(DATA / "du_bao.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["ten_duong", "ngay", "gio", "horizon_min", "thuc_te", "du_bao"])
        w.writeheader()
        w.writerows(rows)
    print(f"Đã tạo data/du_bao.csv: {len(rows)} dòng, {len(DUONG)} đường, "
          f"{days[0].strftime('%d/%m')} – {days[-1].strftime('%d/%m')}, tầm {', '.join(map(str, TAMS))} phút")

if __name__ == "__main__":
    main()
