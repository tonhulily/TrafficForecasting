"""Lưới 15 phút, lịch sử và 80 đặc trưng dùng chung khi học và dự báo."""

import json
from collections import deque
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq
from threadpoolctl import threadpool_limits

from .config import (
    BAD,
    BEGIN,
    BLEND,
    COLUMNS,
    CUT,
    DAY,
    END,
    HIGHWAYS,
    INCIDENT,
    KEY,
    LABELS,
    NTRAIN,
    NVAL,
    QUALITY,
    TEST,
    TZ,
    VALID,
    H,
    dates,
    require,
)


def split_file(src, dest, first=BEGIN, last=END, evaluation=True):
    """Chỉ quét một lần. Ghi phân vùng tạm vào ổ cục bộ, không ghi vào nguồn."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    valid_dates = set(dates(first, last))
    pf = pq.ParquetFile(src)
    names = pf.schema_arrow.names
    cols = COLUMNS + (LABELS if evaluation else [])
    require("imputed_share" in names, "Thiếu imputed_share để loại ô nội suy")
    require(set(cols) <= set(names), f"Thiếu cột {set(cols) - set(names)}")
    cols += [k for k in QUALITY if k in names]
    optional = [k for k in ("imputed_share", "minute_of_day", "dow", "is_weekend") if k in names]
    writers = {}
    counts = dict(
        input_rows=0,
        incident_rows_in_cache=0,
        excluded_local_date=str(INCIDENT),
        kept=0,
        missing_congestion=0,
        imputed=0,
        peak_null=0,
        imputed_filter="verified",
    )
    try:
        for batch in pf.iter_batches(
            batch_size=300_000, columns=list(dict.fromkeys(cols + optional))
        ):
            t = pa.Table.from_batches([batch])
            counts["input_rows"] += len(t)
            # Tách sớm để cả tệp lưu từ lần trước cũng không đưa ngày sự cố vào lưới.
            was_incident = pd.to_datetime(t["date"].to_pandas()).dt.date.eq(INCIDENT).to_numpy()
            if was_incident.any():
                counts["incident_rows_in_cache"] += int(was_incident.sum())
                t = t.filter(pa.array(~was_incident))
                if not len(t):
                    continue
            ts = pd.to_datetime(t["ts_15min"].to_pandas(), utc=True).dt.tz_convert(TZ)
            require(ts.notna().all() and ts.dt.floor("15min").equals(ts), "Sai lưới 15 phút")
            local = ts.dt.date
            require(
                (pd.to_datetime(t["date"].to_pandas()).dt.date == local).all(),
                "date lệch giờ Việt Nam",
            )
            for k, v in [
                ("minute_of_day", ts.dt.hour * 60 + ts.dt.minute),
                ("dow", (ts.dt.dayofweek + 1) % 7 + 1),
                ("is_weekend", ts.dt.dayofweek >= 5),
            ]:
                if k in optional:
                    a = t[k].to_pandas()
                    counts["mismatch_" + k] = counts.get("mismatch_" + k, 0) + int(
                        (a.notna() & a.ne(v)).sum()
                    )
            ok = local.isin(valid_dates)
            if "imputed_share" in names:
                imp = t["imputed_share"].to_pandas().fillna(1).ne(0)
                counts["imputed"] += int((ok & imp).sum())
                ok &= ~imp
            y = t["congestion"].to_pandas()
            counts["missing_congestion"] += int((ok & y.isna()).sum())
            ok &= y.notna()
            require(y[ok].between(0, 1).all(), "congestion ngoài [0,1]")
            counts["peak_null"] += int((ok & t["is_peak"].to_pandas().isna()).sum())
            counts["kept"] += int(ok.sum())
            t = t.select(cols)
            for d, idx in local[ok].groupby(local[ok]).groups.items():
                if d not in writers:
                    writers[d] = pq.ParquetWriter(
                        dest / f"{d}.parquet", t.schema, compression="zstd"
                    )
                part = t.take(pa.array(idx.to_numpy()))
                if evaluation and d + DAY == INCIDENT:
                    day_ts = ts.iloc[idx.to_numpy()]
                    minute = (day_ts.dt.hour * 60 + day_ts.dt.minute).to_numpy()
                    for h in H:
                        col = f"target_{h}min"
                        before = part[col]
                        crossing = pa.array(minute + h >= 1440)
                        masked = pc.if_else(crossing, pa.scalar(None, type=before.type), before)
                        part = part.set_column(
                            part.schema.get_field_index(col), part.schema.field(col), masked
                        )
                writers[d].write_table(part)
    finally:
        for w in writers.values():
            w.close()
    require(set(writers) == valid_dates, f"Thiếu ngày {sorted(valid_dates - set(writers))}")
    counts["days"] = len(writers)
    print("Kiểm tra nguồn", counts, flush=True)
    (dest / "source.json").write_text(json.dumps(counts, indent=2))
    return counts


class Days:
    """Ánh xạ cặp đoạn × chiều sang chỉ số mảng. Không đưa chỉ số này vào mô hình."""

    def __init__(self, root, days, prior=None):
        self.root = Path(root)
        self.keys = pd.MultiIndex.from_arrays([[], []], names=KEY) if prior is None else prior
        for d in days:
            part = pd.read_parquet(self.root / f"{d}.parquet", columns=KEY)
            require(not part.isna().any().any(), f"Khóa trống {d}")
            idx = pd.MultiIndex.from_frame(part.drop_duplicates().astype("int64"))
            self.keys = self.keys.append(idx[~idx.isin(self.keys)])
        self.n = len(self.keys)
        require(self.n > 0, "Không có cặp đoạn và chiều hợp lệ")
        print(f"{self.n:,} cặp đoạn × chiều", flush=True)

    def load(self, d, labels=True, with_quality=False):
        require(d not in BAD, f"Ngày đã loại khỏi dữ liệu {d}")
        part = self.root / f"{d}.parquet"
        qc = (
            [k for k in QUALITY if k in pq.read_schema(part).names]
            if labels or with_quality
            else []
        )
        data = pd.read_parquet(part, columns=COLUMNS + (LABELS if labels else []) + qc)
        data = data.sort_values(KEY + ["ts_15min"], ignore_index=True)
        data["ts_15min"] = pd.to_datetime(data.ts_15min, utc=True)
        data["is_peak"] = data.is_peak.fillna(False).astype(bool)
        ts = data.ts_15min.dt.tz_convert(TZ)
        s = (ts.dt.hour * 4 + ts.dt.minute // 15).to_numpy("int32")
        r = self.keys.get_indexer(pd.MultiIndex.from_frame(data[KEY])).astype("int32")
        idx = r * 96 + s
        require((r >= 0).all() and pd.Index(idx).is_unique, f"Trùng hoặc thiếu khóa ở {d}")
        return data, r, s

    def grid(self, d):
        if d in BAD or not (self.root / f"{d}.parquet").exists():
            return np.full(self.n * 96, np.nan, "f")
        f, r, s = self.load(d, False)
        a = np.full(self.n * 96, np.nan, "f")
        a[r * 96 + s] = f.congestion.to_numpy("f")
        return a


def ratio(a, n, fill=np.nan):
    return np.divide(a, n, out=np.full_like(a, fill, dtype="f"), where=n > 0)


class History:
    """Chỉ cập nhật SAU mỗi ngày. Mỗi chỉ số (loại ngày, đoạn, chiều, slot) có một quan sát/ngày."""

    def __init__(self, n):
        self.n = n
        size = 2 * n * 96
        self.total = np.zeros(size, "f")
        self.sq = np.zeros(size, "f")
        self.count = np.zeros(size, "int16")
        self.jam = np.zeros(size, "int16")
        self.road_sum = np.zeros(n, "d")
        self.road_n = np.zeros(n, "int32")

    def save(self, path, keys):
        k = keys.to_frame(index=False).to_numpy("int64")
        np.savez_compressed(path, keys=k, **{s: x for s, x in vars(self).items() if s != "n"})

    @staticmethod
    def keys(path):
        with np.load(path, allow_pickle=False) as z:
            return pd.MultiIndex.from_arrays(z["keys"].T, names=KEY)

    @classmethod
    def load(cls, path, keys):
        p = cls(len(keys))
        with np.load(path, allow_pickle=False) as z:
            m = len(z["keys"])
            require(
                np.array_equal(keys[:m].to_frame(index=False).to_numpy("int64"), z["keys"]),
                "Sai thứ tự khóa trong hồ sơ",
            )
            p.bins.reshape(4, 2, -1)[:, :, : 96 * m] = z["bins"].reshape(4, 2, -1)
            for s in ("total", "sq", "count", "jam"):
                getattr(p, s).reshape(2, -1)[:, : 96 * m] = z[s].reshape(2, -1)
            for s in ("road_sum", "road_n"):
                getattr(p, s)[:m] = z[s]
        return p

    def update(self, d, r, s, x):
        i = (int(d.weekday() >= 5) * self.n + r) * 96 + s
        self.total[i] += x
        self.sq[i] += x * x
        self.count[i] += 1
        self.jam[i] += x >= 0.6
        self.road_sum += np.bincount(r, weights=x, minlength=self.n)
        self.road_n += np.bincount(r, minlength=self.n).astype("int32")

    def at(self, d, r, s, k):
        target = s + k
        we = ((d.weekday() + target // 96) % 7 >= 5).astype("int32")
        slot = target % 96
        i = (we * self.n + r) * 96 + slot
        n = self.count[i]
        v = self.total[i]
        mean = ratio(v, n)
        sd = np.sqrt(np.maximum(ratio(self.sq[i], n) - mean**2, 0))
        # Lân cận cùng ngày, không cuộn 23:45 sang 00:00 cùng loại ngày.
        lo = i - (slot > 0).astype("int32")
        hi = i + (slot < 95).astype("int32")
        local = ratio(
            v * 2 + self.total[lo] + self.total[hi], n * 2 + self.count[lo] + self.count[hi]
        )
        allmean = float(self.road_sum.sum() / max(1, self.road_n.sum()))
        way = ratio(self.road_sum, self.road_n, allmean)[r]
        hist = np.where(n > 0, mean, way)
        return dict(
            hist=hist,
            hist_n=n,
            hist_sd=sd,
            hist_jam=ratio(self.jam[i], n),
            hist_near=local,
            way_mean=way,
            target_we=we,
            target_slot=slot,
        )


class Window:
    def __init__(self, source):
        self.source = source
        self.buf = deque(maxlen=8)
        self.empty = np.full(source.n * 96, np.nan, "f")

    def ago(self, d, days):
        if d - days * DAY in BAD:
            return self.empty
        for day, x in reversed(self.buf):
            if day == d - days * DAY:
                return x
        return self.empty

    def append(self, d, grid):
        require(d not in BAD, "Không được đưa ngày đã loại vào lịch sử")
        self.buf.append((d, grid))


def lookup(grid, other, r, slot):
    """Tra đúng slot, qua nửa đêm chỉ khi cần. Không dịch theo số dòng."""
    z = grid[r * 96 + slot % 96]
    m = (slot < 0) | (slot >= 96)
    z[m] = other[r[m] * 96 + slot[m] % 96]
    return z


def checked_labels(f, r, s, h, grid, next_grid):
    y = f[f"target_{h}min"].to_numpy("float64", na_value=np.nan)
    require(np.all(np.isnan(y) | ((y >= 0) & (y <= 1))), f"Nhãn h={h} ngoài [0,1]")
    match = lookup(grid, next_grid, r, s + h // 15)
    present = np.isfinite(y)
    both = present & np.isfinite(match)
    good = both & np.isclose(y, match, atol=2e-6, rtol=0)
    stats = dict(
        raw=int(present.sum()),
        missing=int((~present).sum()),
        no_clean_target=int((present & ~np.isfinite(match)).sum()),
        disagree=int((both & ~good).sum()),
        verified=int(good.sum()),
    )
    return y, good, stats


def group_mean(values, code):
    ok = (code >= 0) & np.isfinite(values)
    u = code[ok]
    result = np.full(len(values), np.nan, "f")
    counts = np.zeros(len(values), "f")
    if ok.any():
        n = np.bincount(u)
        result[ok] = ratio(np.bincount(u, weights=values[ok]), n)[u]
        counts[ok] = n[u]
    return result, counts


def make_base(d, f, r, s, grid, window):
    x = f.congestion.to_numpy("f")
    yesterday = window.ago(d, 1)

    def lag(j):
        return lookup(grid, yesterday, r, s - j)

    lag1, lag2, lag3, lag4, lag8 = map(lag, (1, 2, 3, 4, 8))
    stack = np.array([x, lag1, lag2, lag3, lag4])
    n = np.isfinite(stack).sum(0)
    avg = ratio(np.nansum(stack, axis=0), n)
    sd = np.sqrt(np.maximum(ratio(np.nansum(stack * stack, axis=0), n) - avg**2, 0))
    rn = f.road_name.astype("string").str.strip().replace("", pd.NA)
    rc = pd.factorize(rn)[0]
    group = np.where(rc >= 0, rc * 96 + s, -1)
    street, cnt = group_mean(x, group)
    peer = ratio(street * cnt - x, cnt - 1)
    street_d, _ = group_mean(x - lag2, group)
    city, _ = group_mean(x, s)
    city_change, _ = group_mean(x - lag2, s)
    highway = pd.Categorical(f.highway, categories=HIGHWAYS).codes.astype("int32")
    byclass, _ = group_mean(x, highway * 96 + s)
    phase = 2 * np.pi * s / 96
    return dict(
        now=x,
        lag1=lag1,
        lag2=lag2,
        lag3=lag3,
        lag4=lag4,
        lag8=lag8,
        d15=x - lag1,
        d30=x - lag2,
        d60=x - lag4,
        d120=x - lag8,
        acc=x - 2 * lag1 + lag2,
        obs1h=n,
        mean1h=avg,
        sd1h=sd,
        range1h=np.nanmax(stack, 0) - np.nanmin(stack, 0),
        peak=f.is_peak.to_numpy("int8"),
        slot=s,
        sin_day=np.sin(phase),
        cos_day=np.cos(phase),
        weekday=np.full(len(x), d.weekday()),
        weekend=np.full(len(x), int(d.weekday() >= 5)),
        direction=f.direction.to_numpy("int32"),
        highway=highway,
        sources=f.n_sources.to_numpy("f", na_value=np.nan),
        street=street,
        peers=peer,
        n_street=cnt,
        street_d30=street_d,
        x_peer=x - peer,
        city=city,
        city_d30=city_change,
        road_type_mean=byclass,
        yesterday=yesterday[r * 96 + s],
        lastweek=window.ago(d, 7)[r * 96 + s],
    )


def base_features(d, r, s, h, base, window, prof, current):
    k = h // 15
    # Với h <= 60 phút, cả hai mốc lịch sử đều nằm trước thời điểm phát dự báo.
    yd = lookup(window.ago(d, 1), window.ago(d, 0), r, s + k)
    wk = lookup(window.ago(d, 7), window.ago(d, 6), r, s + k)
    x = base["now"]
    target = prof.at(d, r, s, k)
    b = target["hist"]
    return {
        **base,
        **target,
        "yday_target": yd,
        "week_target": wk,
        "yday_slope": yd - base["yesterday"],
        "week_slope": wk - base["lastweek"],
        "hist_now": current["hist"],
        "hist_slope": b - current["hist"],
        "anom_now": x - current["hist"],
        "anom_target": x - b,
        "anom_smooth": x - target["hist_near"],
        "expected_change": target["hist_near"] - current["hist_near"],
        "yday_diff": x - base["yesterday"],
        "week_diff": x - base["lastweek"],
        "hist_spread": b - target["hist_near"],
    }


def matrix(feat, idx):
    out = np.empty((len(idx), len(feat)), "f")
    for j, values in enumerate(feat.values()):
        out[:, j] = values[idx]
    return out


# Mỗi hàng của bản đồ liên hệ tương ứng một cặp mã đoạn và chiều.
# Tại d, chỉ dùng tối đa 7 ngày đã hoàn tất. Các ô trống không được coi là 0.
def past_links(src, win, d):
    n = src.n
    pick = np.full((n, 3), -1, "i")
    weight = np.zeros((n, 3), "f")
    saved_name = np.full(n, None, object)
    prev = next(
        (d - k * DAY for k in range(1, 8) if d - k * DAY >= BEGIN and d - k * DAY not in BAD), None
    )
    if prev is None:
        return pick, weight, saved_name
    q, rr, _ = src.load(prev, False)
    rn = q.road_name.astype("string").str.strip().replace("", pd.NA)
    names = pd.DataFrame({"id": rr, "name": rn}).dropna().drop_duplicates()
    names = names[~names.id.duplicated(keep=False)]
    saved_name[names.id.to_numpy()] = names.name.to_numpy(object)
    way = np.asarray(src.keys.get_level_values(0), dtype="int64")
    changes = []
    for k in range(1, 8):
        arr = win.ago(d, k).reshape(n, 96)
        changes.append(arr[:, 2:] - arr[:, :-2])
    delta = np.concatenate(changes, axis=1)
    # Độ tương đồng cosin giữa các biến động 30 phút trên cùng những ô có dữ liệu.
    with threadpool_limits(limits=1, user_api="blas"):
        for _, g in names.groupby("name", sort=False, observed=True):
            ids = np.sort(g.id.to_numpy("i"))
            if len(ids) < 2:
                continue
            z = delta[ids]
            seen = np.isfinite(z).astype("f")
            z = np.nan_to_num(z, nan=0.0)
            overlap = seen @ seen.T
            ss = (z * z) @ seen.T
            denom = np.sqrt(ss * ss.T)
            sim = np.divide(z @ z.T, denom, out=np.zeros_like(ss), where=denom > 1e-7)
            sim *= overlap / (overlap + 96.0)
            sim[(overlap < 48) | (way[ids, None] == way[None, ids]) | (sim < 0.10)] = 0.0
            order = np.argsort(-sim, axis=1, kind="stable")[:, :3]
            val = np.take_along_axis(sim, order, axis=1)
            k = val.shape[1]
            pick[ids, :k] = np.where(val > 0, ids[order], -1)
            weight[ids, :k] = val
    return pick, weight, saved_name


def link_features(links, f, r, s, base, grid):
    pick, w, names = links
    name = f.road_name.astype("string").str.strip().fillna("").to_numpy(object)
    ok_name = (name == names[r]) & (name != "")
    key = 96 * r + s
    codes = np.full_like(grid, -1, dtype="i")
    codes[key] = np.where(ok_name, r, -1)
    slope = np.full_like(grid, np.nan)
    slope[key] = base["d30"]
    total = np.zeros(len(r), "f")
    vals = np.zeros_like(total)
    jams = np.zeros_like(total)
    trend = np.zeros_like(total)
    wt = np.zeros_like(total)
    num = np.zeros_like(total)
    for i in range(3):
        j = pick[r, i]
        loc = 96 * np.maximum(j, 0) + s
        good = ok_name & (j >= 0) & (codes[loc] == j) & np.isfinite(grid[loc])
        a = w[r, i] * good
        total += a
        vals += np.where(good, grid[loc], 0.0) * a
        jams += a * (grid[loc] >= 0.6)
        num += good
        b = a * np.isfinite(slope[loc])
        wt += b
        trend += b * np.nan_to_num(slope[loc])
    center = ratio(vals, total)
    return dict(
        link_n=num,
        link_strength=total,
        link_mean=center,
        link_gap=base["now"] - center,
        link_jam=ratio(jams, total),
        link_d30=ratio(trend, wt),
    )


def other_features(f, r, s, base):
    # So sánh trong cùng ô. Không gom các dòng thiếu tên thành một đường.
    x = base["now"]
    name = f.road_name.astype("string").str.strip().replace("", pd.NA)
    road = pd.factorize(name)[0]
    group = np.where(road >= 0, road * 96 + s, -1)

    def others(v):
        m, n = group_mean(v, group)
        return ratio(m * n - v, n - 1)

    moment = others(x * x)
    sd = np.sqrt(np.maximum(0, moment - base["peers"] ** 2))
    way = 96 * pd.factorize(f.osm_way_id)[0] + s
    avg, n = group_mean(x, way)
    other_way_dir = ratio(avg * n - x, n - 1)
    return dict(
        road_sd=sd,
        road_jam=others((x >= 0.6).astype("f")),
        road_slow=others((x >= 0.4).astype("f")),
        road_zero=others((x == 0).astype("f")),
        way_other_dir=other_way_dir,
        way_dir_gap=x - other_way_dir,
    )


def extend_base(d, f, r, s, grid, window, links):
    b = make_base(d, f, r, s, grid, window)
    for k in QUALITY:
        b[k] = f[k].to_numpy("f", na_value=np.nan) if k in f else np.full(len(f), np.nan, "f")
    b.update(other_features(f, r, s, b))
    b.update(link_features(links, f, r, s, b, grid))
    return b


# Thêm tần suất mức theo đoạn, chiều, ngày thường/cuối tuần và khung giờ.
class LevelHistory(History):
    def __init__(self, n):
        super().__init__(n)
        self.bins = np.zeros((4, 2 * n * 96), "int32")

    def update(self, d, r, s, x):
        super().update(d, r, s, x)
        i = (int(d.weekday() >= 5) * self.n + r) * 96 + s
        levels = np.searchsorted(CUT, x.astype("d"), side="right")
        self.bins[levels, i] += 1  # mỗi khóa xuất hiện tối đa một lần mỗi ngày

    def at(self, d, r, s, k):
        a = super().at(d, r, s, k)
        slot = a["target_slot"]
        i = (a["target_we"] * self.n + r) * 96 + slot
        lo, hi = i - (slot > 0).astype("i"), i + (slot < 95).astype("i")
        denom = 2 * self.count[i] + self.count[lo] + self.count[hi]
        for j, row in enumerate(self.bins):
            a[f"local_p{j}"] = ratio(2 * row[i] + row[lo] + row[hi], denom)
        return a


def make_features(d, r, s, h, base, window, prof, current):
    v = base_features(d, r, s, h, base, window, prof, current)
    # Tất cả thống kê trong khung hiện tại đều cần đợi khung đó kết thúc.
    for k, a in {
        "network_anom": v["anom_now"],
        "share_zero": (base["now"] == 0).astype("f"),
        "share_multi": np.where(
            np.isfinite(base["sources"]), (base["sources"] >= 2).astype("f"), np.nan
        ),
        "network_expected": v["expected_change"],
    }.items():
        v[k] = group_mean(a, s)[0]
    v["relative_anom"] = v["anom_now"] - v["network_anom"]
    return v


def sample(path, day, h, feat, y, mask, limit):
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return
    if len(idx) > limit:
        idx = np.random.default_rng(day.toordinal() * 100 + h).choice(idx, limit, replace=False)
    out = Path(path) / str(h)
    out.mkdir(exist_ok=True, parents=True)
    a = matrix({**feat, "__value": y, "__label": np.searchsorted(CUT, y, side="right")}, idx)
    np.save(out / f"{day}.npy", a, allow_pickle=False)


def build(root, run, cache):
    """Mỗi nhãn phải xảy ra trước ranh giới kế tiếp. Thống kê học chỉ đến hôm qua."""
    ntrain, nval = NTRAIN, NVAL
    day_list = dates(BEGIN, TEST - DAY)
    src = Days(root, day_list)
    window = Window(src)
    prof = LevelHistory(src.n)
    audit = []
    names = None
    frozen = None
    current_grid = src.grid(BEGIN)
    for i, d in enumerate(day_list):
        if d == VALID:
            import copy

            frozen = copy.deepcopy(prof)
        if i % 5 == 0:
            print(f"Tạo dữ liệu học {d}", flush=True)
        f, r, s = src.load(d)
        grid = current_grid if i == 0 or day_list[i - 1] + DAY == d else src.grid(d)
        current_grid = src.grid(d + DAY) if d + DAY < TEST else window.empty
        window.append(d, grid)
        x = f.congestion.to_numpy("f")
        links = past_links(src, window, d)
        base = extend_base(d, f, r, s, grid, window, links)
        if d == VALID:
            frozen_links = links
        cur = prof.at(d, r, s, 0)
        if frozen is not None:
            fcur = frozen.at(d, r, s, 0)
            fbase = {**base, **link_features(frozen_links, f, r, s, base, grid)}
        part, cut = (
            ("fit", VALID) if d < VALID else (("stop", BLEND) if d < BLEND else ("blend", TEST))
        )
        for h in H:
            y, ok, a = checked_labels(f, r, s, h, grid, current_grid)
            # Đúng 00:00 của fold sau cũng bị loại.
            valid = ok & (s + h // 15 < (cut - d).days * 96)
            audit.append(dict(date=d, h=h, part=part, **a, before_boundary=int(valid.sum())))
            feat = make_features(d, r, s, h, base, window, prof, cur)
            if names is None:
                names = list(feat)
                require(
                    not any("target_" in k and k.endswith("min") for k in names), "Có nhãn trong X"
                )
            require(list(feat) == names, "Thứ tự cột thay đổi")
            if d < VALID:
                # Để có ít nhất một tuần làm lịch sử. Không dùng ngày thiếu làm nhãn.
                if d >= BEGIN + 7 * DAY:
                    sample(cache / "fit", d, h, feat, y, valid, ntrain)
            else:
                sample(
                    cache / "extra",
                    d,
                    h,
                    feat,
                    y,
                    ok & (s + h // 15 < (TEST - d).days * 96),
                    ntrain,
                )
                ff = make_features(d, r, s, h, fbase, window, frozen, fcur)
                sample(cache / part, d, h, ff, y, valid, nval)
                del ff
            del feat
        prof.update(d, r, s, x)
        del f, base, cur
        if frozen is not None:
            del fbase, fcur
    prof.save(run / "history.npz", src.keys)
    pd.DataFrame(audit).to_csv(run / "labels_train.csv", index=False)
    return names


def samples(cache, h, sets):
    paths = [f for part in sets for f in sorted((Path(cache) / part / str(h)).glob("*.npy"))]
    require(bool(paths), f"Không có mẫu cho {sets}, {h}")
    arrays = [np.load(p, mmap_mode="r") for p in paths]
    x = np.empty((sum(len(a) for a in arrays), arrays[0].shape[1] - 2), "f")
    y = np.empty((len(x), 2), "f")
    i = 0
    for a in arrays:
        x[i : i + len(a)] = a[:, :-2]
        y[i : i + len(a)] = a[:, -2:]
        i += len(a)
    return x, y
