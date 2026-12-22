"""Kiểm tra nhanh bằng dữ liệu giả, không cần Drive hoặc Google Cloud."""

import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pandas as pd

from .config import BAD, INCIDENT, Run
from .features import Window
from .models import classes
from .predict import main
from .publish import P_COLS, write_sql
from .storage import save_forecast


class ForecastTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)

    def run_for(self, period):
        return Run(self.path, self.path, period)

    def test_calendar(self):
        self.assertEqual([d.day for d in self.run_for("09_15_bo_10").days], [9, 11, 12, 13, 14, 15])
        self.assertEqual([d.day for d in self.run_for("16_22").days], list(range(16, 23)))
        self.assertFalse(set(self.run_for("23_28").days) & BAD)

    def test_do_not_shift_history_over_incident(self):
        win = Window(SimpleNamespace(n=1))
        for n in [-1, 1, 2, 3, 4, 5, 6]:
            win.append(INCIDENT + timedelta(days=n), np.full(96, n))
        self.assertTrue(np.isnan(win.ago(date(2026, 12, 17), 7)).all())
        self.assertTrue((win.ago(date(2026, 12, 17), 6) == 1).all())
        with self.assertRaises(ValueError):
            win.append(INCIDENT, np.zeros(96))

    def test_thresholds(self):
        np.testing.assert_array_equal(classes([0, 0.19999, 0.2, 0.4, 0.6, 1]), [0, 0, 1, 2, 3, 3])

    def test_forecast_contract(self):
        run = self.run_for("09_15_bo_10")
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
            save_forecast(run, f, run.days[0], 15, [0.4], folder, created)
        f["ts_15min"] = pd.Timestamp("2026-12-09T15:30Z")
        with self.assertRaises(ValueError):
            save_forecast(
                run,
                pd.concat([f, f], ignore_index=True),
                run.days[0],
                15,
                [0.4, 0.5],
                folder,
                created,
            )
        entry = save_forecast(run, f, run.days[0], 30, [0.4], folder, created)
        row = pd.read_parquet(folder / entry["file"])
        self.assertEqual(list(row), P_COLS)
        self.assertEqual(row.target_ts.iloc[0], pd.Timestamp("2026-12-09T16:00Z"))
        self.assertEqual(row.model_version.iloc[0], run.version)

    def test_sql_period_and_transaction(self):
        sql = write_sql(self.run_for("09_15_bo_10"), "p", "e", 12)
        self.assertNotIn("2026-12-10", sql)
        self.assertIn("BEGIN TRANSACTION", sql)
        self.assertIn("COMMIT TRANSACTION", sql)
        self.assertIn(".evaluation", sql)
        self.assertNotIn(".evaluation", write_sql(self.run_for("29"), "p", None, 3))

    def test_default_preview_does_not_publish_or_train(self):
        with (
            patch("forecasting.predict.locate", return_value=self.path),
            patch("forecasting.predict.prepare_local", return_value={}),
            patch("forecasting.predict.publish") as publish,
            patch("forecasting.predict.refresh") as refresh,
            patch("lightgbm.train") as train,
            patch("builtins.print"),
        ):
            main(["--period", "09_15_bo_10", "--work", str(self.path)])
            publish.assert_not_called()
            refresh.assert_not_called()
            train.assert_not_called()


if __name__ == "__main__":
    unittest.main()
