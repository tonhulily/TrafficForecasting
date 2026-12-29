"""Kiểm thử ngoại tuyến bằng dữ liệu giả. Không cần Drive hoặc BigQuery."""

import json
import tempfile
import unittest
import zipfile
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

from . import config as cfg
from . import evaluate, extract, features, predict, publish, train, validation
from .config import (
    BAD,
    BEGIN,
    BLEND,
    DAY,
    END,
    EXPECTED,
    INCIDENT,
    LABELS,
    NEW,
    OLD,
    OLD_CREATED,
    QUALITY,
    TEST,
    TZ,
    VALID,
    H,
    dates,
    session,
)
from .models import classes
from .storage import checksum, save_forecast


def make(day):
    ts = pd.date_range(str(day), periods=96, freq="15min", tz=TZ).tz_convert("UTC")
    allf = []
    for way in range(3 if day < TEST else 4):
        s = np.arange(96)
        vals = 0.46 + 0.40 * np.sin((s + way + day.weekday() * 0.15) / 4)
        a = pd.DataFrame(
            dict(
                date=day,
                ts_15min=ts,
                osm_way_id=way + 1,
                direction=1,
                congestion=vals,
                road_name="abc" if way < 2 else "def",
                is_peak=(s >= 15) & (s < 76),
                highway="primary",
                n_sources=1,
                imputed_share=0.0,
            )
        )
        for k in QUALITY:
            a[k] = 0.1
        for h in H:
            a["target_%dmin" % h] = 0.46 + 0.40 * np.sin(
                (s + way + day.weekday() * 0.15 + h // 15) / 4
            )
        allf.append(a)
    return pd.concat(allf, ignore_index=True)


def data_file(path, days, labels):
    a = pd.concat([make(d) for d in days], ignore_index=True)
    if not labels:
        a = a.drop(columns=LABELS)
    a.to_parquet(path, index=False)
    return dict(
        n=len(a),
        size=path.stat().st_size,
        sha256=checksum(path),
        file=path.name,
        meta=dict(first=str(days[0]), last=str(days[-1]), filter="imputed_share=0"),
    )


class ForecastTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def test_do_not_shift_history_over_incident(self):
        win = features.Window(SimpleNamespace(n=1))
        for n in [-1, 1, 2, 3, 4, 5, 6]:
            win.append(INCIDENT + timedelta(days=n), np.full(96, n))
        self.assertTrue(np.isnan(win.ago(date(2026, 12, 17), 7)).all())
        self.assertTrue((win.ago(date(2026, 12, 17), 6) == 1).all())
        with self.assertRaises(ValueError):
            win.append(INCIDENT, np.zeros(96))

    def test_thresholds(self):
        np.testing.assert_array_equal(classes([0, 0.19999, 0.2, 0.4, 0.6, 1]), [0, 0, 1, 2, 3, 3])

    def test_forecast_contract(self):
        run = cfg.Run(self.path, self.path)
        day = date(2026, 12, 9)
        f = pd.DataFrame(
            dict(
                date=["2026-12-09"],
                ts_15min=[pd.Timestamp("2026-12-09T16:45Z")],
                osm_way_id=[123],
                direction=[1],
            )
        )
        folder = self.path / "out"
        folder.mkdir()
        created = pd.Timestamp("2026-12-22T00:00Z")
        with self.assertRaises(ValueError):
            save_forecast(run, f, day, 15, [0.4], folder, created)
        f["ts_15min"] = pd.Timestamp("2026-12-09T15:30Z")
        with self.assertRaises(ValueError):
            save_forecast(
                run,
                pd.concat([f, f], ignore_index=True),
                day,
                15,
                [0.4, 0.5],
                folder,
                created,
            )
        entry = save_forecast(run, f, day, 30, [0.4], folder, created)
        row = pd.read_parquet(folder / entry["file"])
        self.assertEqual(list(row), cfg.PC)
        self.assertEqual(row.target_ts.iloc[0], pd.Timestamp("2026-12-09T16:00Z"))
        self.assertEqual(row.model_version.iloc[0], run.version)

    def test_calendar(self):
        self.assertEqual((VALID.day, BLEND.day, TEST.day, END.day), (16, 19, 23, 28))
        self.assertEqual(len(dates(BEGIN + 7 * DAY, TEST - DAY)), 40)
        self.assertTrue(set(dates(BEGIN, END)).isdisjoint(BAD))
        self.assertEqual(len(cfg.FEATURES), 80)
        self.assertEqual(len(EXPECTED), 18)
        self.assertEqual(sum(EXPECTED.values()), 8398056)
        self.assertEqual(NEW, "tv1_final22_23_28_v1_ea01ae63131c")

    def test_filters_and_target_across_incident(self):
        f = make(INCIDENT - DAY)
        f.loc[0, "imputed_share"] = 0.25
        f.loc[1, "imputed_share"] = np.nan
        file = self.path / "test.parquet"
        f.to_parquet(file)
        features.split_file(file, self.path, INCIDENT - DAY, INCIDENT - DAY)
        clean = pd.read_parquet(self.path / f"{INCIDENT - DAY}.parquet")
        self.assertEqual(len(clean), len(f) - 2)
        self.assertEqual(clean.target_60min.isna().sum(), 12)
        f.drop(columns="imputed_share").to_parquet(file)
        with self.assertRaises(ValueError):
            features.split_file(file, self.path, INCIDENT - DAY, INCIDENT - DAY)

    def test_preview_is_offline(self):
        with (
            patch.object(publish, "prepare", return_value={}) as preview,
            patch.object(publish, "login") as login,
            patch.object(train.lgb, "train") as fit,
        ):
            predict.main(["--work", str(self.path), "--period", "23_28"])
            self.assertEqual(
                preview.call_args.args[0], self.path / cfg.RELEASE / cfg.RESULT / "23_28"
            )
            login.assert_not_called()
            fit.assert_not_called()

    def test_reject_foreign_path_or_older_date(self):
        with self.assertRaises(ValueError):
            publish.result_folder(self.path, "dashboard_../bad")
        with self.assertRaises(ValueError):
            predict.main(["--work", str(self.path), "--date", "2026-12-28"])
        with self.assertRaises(ValueError):
            publish.append_sql("staging", TEST, 7)

    def test_reject_bad_manifest(self):
        (self.path / "complete.json").write_text(json.dumps({"model": cfg.ORIG_SIG}))
        with self.assertRaises(ValueError):
            validation.prepare(self.path, self.path)

    def test_state_and_no_duplicate_write(self):
        old = [
            dict(d=d, h=h, n=n, v=OLD, t=pd.Timestamp(OLD_CREATED), dup=0, sum_pred=0)
            for (d, h), n in EXPECTED.items()
        ]
        plan = {"stamp": pd.Timestamp(cfg.RELEASE_CREATED), "sums": dict.fromkeys(EXPECTED, 0.0)}
        self.assertEqual(publish.classify(old, [], plan), "ready")
        for rows in [old[:-1], [dict(old[0], dup=1)] + old[1:], [dict(old[0], v=NEW)] + old[1:]]:
            with self.assertRaises(ValueError):
                publish.classify(rows, [], plan)
        with self.assertRaises(ValueError):
            publish.classify(old, [{}], plan)
        with (
            patch.object(publish, "stage") as stage,
            patch.object(publish, "schemas"),
            patch.object(publish, "inspect", return_value="already"),
        ):
            publish.publish(None, plan, "")
            publish.publish(None, plan, publish.CONFIRM)
            stage.assert_not_called()

    def test_sql_scope_and_backup(self):
        sql = publish.change_sql("stage_p", "stage_e", {"stamp": pd.Timestamp(cfg.RELEASE_CREATED)})
        for fragment in [
            "BEGIN TRANSACTION",
            "UPDATE",
            "INSERT INTO",
            "COMMIT TRANSACTION",
            str(TEST),
            str(END),
            "p.target_ts=s.target_ts",
            "p.direction=s.direction",
            OLD,
            NEW,
        ]:
            self.assertIn(fragment, sql)
        self.assertNotIn("DELETE FROM", sql)
        self.assertIn("INTERVAL 7 DAY", publish.archive_sql("backup"))
        extra = publish.append_sql("stage", END + DAY, 27)
        self.assertNotIn("evaluation", extra)
        self.assertNotIn("UPDATE", extra)
        self.assertIn("COUNT(*)=0", extra)

    def test_small_training_and_evaluation(self):
        """Học 9 mô hình nhỏ, tải lại, kiểm tra nhãn và chấm 6 ngày có đoạn mới."""
        data = self.path / cfg.REV / "data"
        data.mkdir(parents=True)
        ref = data.parent / cfg.REF_FOLDER / "23_28"
        ref.mkdir(parents=True)
        snaps = [
            data_file(data / "a.parquet", dates(BEGIN, VALID - DAY), True),
            data_file(data / "b.parquet", dates(VALID, TEST - DAY), True),
        ]
        obs = data_file(data / "c.parquet", dates(VALID, END), False)
        (ref / "complete.json").write_text(json.dumps({"source": obs}))
        for d in dates(TEST, END):
            f = make(d)
            for h in H:
                t = f.ts_15min
                pd.DataFrame(
                    dict(
                        date=d,
                        forecast_ts=t,
                        target_ts=t + pd.Timedelta(minutes=h),
                        horizon_min=h,
                        osm_way_id=f.osm_way_id,
                        direction=1,
                        created_at=pd.Timestamp(OLD_CREATED),
                        model_version=OLD,
                        congestion_pred=f.congestion,
                    )
                ).to_parquet(ref / f"pred_{d}_{h}.parquet", index=False)
        with (
            patch.object(extract, "TRAIN_CACHES", snaps),
            patch.object(extract, "OBS_SHA", obs["sha256"]),
            patch.object(features, "NTRAIN", 270),
            patch.object(features, "NVAL", 170),
            patch.object(train, "ROUNDS", 3),
            patch.object(train, "REG_ROUNDS", 3),
            patch.object(extract, "login", side_effect=AssertionError("Không truy vấn thật")),
            patch("builtins.print"),
        ):
            with session(self.path) as run:
                store = train.train(run)
            self.assertNotEqual(store, self.path / cfg.RELEASE / "models")
            with patch.object(train.lgb, "train", side_effect=AssertionError("Không học lại")):
                with session(self.path) as run:
                    self.assertEqual(store, train.train(run))
                with session(self.path) as run:
                    folder = evaluate.evaluate(run, store)
            self.assertEqual(len(list(store.glob("h*.txt"))), 9)
            self.assertEqual(len(list(folder.glob("pred_*.parquet"))), 18)
            a = pd.read_parquet(folder / "evaluation.parquet")
            self.assertEqual(list(a), cfg.EC)
            self.assertEqual(len(a), 36)
            self.assertEqual(
                a.query(
                    "granularity=='doan' and model=='final_index' and scope=='cả ngày'"
                ).n.sum(),
                6 * 384 * 3 - 4 * (1 + 2 + 4),
            )
            with zipfile.ZipFile(folder / "TV1_So_sanh_08_22.zip") as z:
                self.assertEqual(len(pd.read_csv(z.open("theo_ngay.csv"))), 288)
                labels = pd.read_csv(z.open("kiem_tra_nhan_hoc.csv"))
                self.assertNotIn(str(INCIDENT), labels.date.unique())
                for last in [VALID - DAY, BLEND - DAY, TEST - DAY]:
                    self.assertEqual(
                        labels.loc[labels.date == str(last), "before_boundary"].tolist(),
                        [3 * 95, 3 * 94, 3 * 92],
                    )
            with self.assertRaises(ValueError):
                validation.prepare(folder, self.path)
            self.assertFalse((self.path / cfg.RELEASE).exists())


if __name__ == "__main__":
    unittest.main()
