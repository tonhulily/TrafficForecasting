"""
Tách kết quả 09_du_bao.sql (mọi tuyến, ~33 MB) thành file nhỏ cho trang 7 "Dự báo":

    data/du_bao_ds.csv        danh sách tuyến: id, ten_duong, loai, so_doan, so_dong, ti_le_tac
                              (ti_le_tac = % mốc thực tế ở mức Tắc, để trang chọn tuyến mặc định đáng xem)
                              (xếp theo số đoạn giảm dần, tuyến lớn lên đầu)
    data/du_bao/<id>.csv      mỗi tuyến một file: ngay, gio, horizon_min, thuc_te, du_bao

Trang chỉ tải danh sách lúc mở, chọn tuyến nào mới tải file tuyến đó.
Ghi vào thư mục tạm rồi mới tráo, nên dashboard không bao giờ đọc giữa chừng.
Không phụ thuộc google-cloud-bigquery: export_bigquery.py gọi ghi() sau khi truy vấn xong.
"""
import csv
import os
import shutil
import tempfile
from collections import OrderedDict

COT_TUYEN = ["ngay", "gio", "horizon_min", "thuc_te", "du_bao"]

def ghi(data_dir, header, rows):
    if not rows:
        return 0
    i = {c: header.index(c) for c in ["ten_duong", "loai", "so_doan"] + COT_TUYEN}
    tuyen = OrderedDict()
    for r in rows:
        ten = r[i["ten_duong"]]
        if not ten:
            continue
        t = tuyen.setdefault(ten, {"loai": r[i["loai"]], "so_doan": r[i["so_doan"]], "dong": []})
        t["dong"].append([r[i[c]] for c in COT_TUYEN])
    if not tuyen:
        return 0

    thu_tu = sorted(tuyen.items(), key=lambda kv: (-int(kv[1]["so_doan"] or 0), kv[0]))
    dich = os.path.join(data_dir, "du_bao")
    tam = tempfile.mkdtemp(dir=data_dir, prefix="du_bao_tmp_")
    ds_tam = os.path.join(tam, "_ds.csv")
    try:
        with open(ds_tam, "w", newline="", encoding="utf-8") as f_ds:
            w_ds = csv.writer(f_ds, lineterminator="\n")
            w_ds.writerow(["id", "ten_duong", "loai", "so_doan", "so_dong", "ti_le_tac"])
            for n, (ten, t) in enumerate(thu_tu, 1):
                ma = f"t{n:04d}"
                with open(os.path.join(tam, ma + ".csv"), "w", newline="", encoding="utf-8") as f:
                    w = csv.writer(f, lineterminator="\n")
                    w.writerow(COT_TUYEN)
                    w.writerows(sorted(t["dong"], key=lambda d: (d[0], d[1], int(d[2]))))
                tt = [float(d[3]) for d in t["dong"] if d[3] not in ("", None)]
                ti_le = round(sum(v >= 0.6 for v in tt) / len(tt), 3) if tt else ""
                w_ds.writerow([ma, ten, t["loai"], t["so_doan"], len(t["dong"]), ti_le])
        ds_moi = os.path.join(data_dir, "du_bao_ds.csv.tmp")
        os.replace(ds_tam, ds_moi)
        cu = dich + "_cu"
        if os.path.exists(cu):
            shutil.rmtree(cu)
        if os.path.exists(dich):
            os.replace(dich, cu)
        os.replace(tam, dich)                                  # thư mục tuyến mới
        os.replace(ds_moi, os.path.join(data_dir, "du_bao_ds.csv"))  # rồi mới tới danh sách
        if os.path.exists(cu):
            shutil.rmtree(cu)
    finally:
        if os.path.exists(tam):
            shutil.rmtree(tam)
    return len(thu_tu)