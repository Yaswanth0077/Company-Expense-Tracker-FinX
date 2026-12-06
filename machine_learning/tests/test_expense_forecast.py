"""Check weekly leakage boundaries, artifact inference and budget arithmetic."""

import json
import sys
import unittest
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from expense_forecast import (
    FEATURES, LAGS, WINDOWS, forecast_department_expenses, posted_expenses, predict_budget, weekly_panel,
)
from phase2_data import ROOT, load_verified_datasets
from train_expense_forecaster import rolling_backtest, supervised


class ConstantWeeklyModel:
    def predict(self, features):
        return np.full(len(features), 700.0)


class ExpenseForecastTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle = joblib.load(ROOT / "models" / "expense_forecaster.joblib")
        cls.datasets, cls.metadata = load_verified_datasets()
        cls.transactions = cls.datasets["transactions"]
        cls.metrics = json.loads((ROOT / "reports" / "expense_forecaster_metrics.json").read_text(encoding="utf-8"))

    def test_weekly_posted_expenses_and_incomplete_weeks(self):
        dates = ["2026-01-05", "2026-01-07", "2026-01-08", "2026-01-12"]
        rows = pd.DataFrame({"date": dates, "department": "Engineering", "amount_inr": [12, 20, 90, 900],
                             "transaction_status": ["posted", "posted", "pending", "posted"],
                             "transaction_type": ["expense", "income", "expense", "expense"]})
        panel = weekly_panel(posted_expenses(rows), ["Engineering", "Sales"], "2026-01-05", "2026-01-15")
        self.assertEqual(panel.index.tolist(), [pd.Timestamp("2026-01-05")])
        self.assertEqual(panel.iloc[0].to_dict(), {"Engineering": 12.0, "Sales": 0.0})

    def test_lags_and_backtest_do_not_consume_target_weeks(self):
        index = pd.date_range("2025-12-01", periods=18, freq="W-MON")
        panel = pd.DataFrame({"Engineering": np.arange(18, dtype=float)}, index=index)
        edited = panel.copy()
        edited.iloc[10:] += 1000
        x, y = supervised(panel)
        x_edited, y_edited = supervised(edited)
        self.assertEqual(x.iloc[2]["lag_1"], 9)
        self.assertEqual(x.iloc[2]["mean_4"], 7.5)
        pd.testing.assert_frame_equal(x.iloc[:3], x_edited.iloc[:3])
        self.assertEqual(y[2] + 1000, y_edited[2])
        bounds = {"start": str(index[10].date()), "end": str((index[-1] + pd.Timedelta(days=6)).date())}
        first = rolling_backtest(self.bundle, panel, bounds)
        second = rolling_backtest(self.bundle, edited, bounds)
        self.assertTrue((first["week_start"] >= first["origin"]).all())
        self.assertTrue((first["week_start"] + pd.Timedelta(days=6) <= pd.Timestamp(bounds["end"])).all())
        orig = first.loc[first["origin"].eq(index[10])]
        mutated = second.loc[second["origin"].eq(index[10])]
        pd.testing.assert_series_equal(orig["forecast_inr"], mutated["forecast_inr"])
        self.assertFalse(orig["actual_inr"].equals(mutated["actual_inr"]))

    def test_saved_pipeline_forecasts_four_weeks_and_ignores_future_data(self):
        self.assertEqual(self.bundle["feature_schema"], FEATURES)
        self.assertEqual(self.bundle["dataset_version"], self.metadata["dataset_version"])
        self.assertEqual(self.bundle["model_name"], self.metrics["selected_model"])
        cutoff = pd.Timestamp("2026-08-15")
        forecast = forecast_department_expenses(self.bundle, self.transactions, "Engineering", cutoff)
        future_changed = self.transactions.copy()
        future_changed.loc[future_changed["date"] > cutoff, "amount_inr"] *= 100
        comparison = forecast_department_expenses(self.bundle, future_changed, "Engineering", cutoff)
        pd.testing.assert_frame_equal(forecast, comparison)
        self.assertEqual(forecast["week_start"].tolist(), pd.date_range("2026-08-17", periods=4, freq="W-MON").tolist())
        self.assertTrue(forecast["forecast_inr"].ge(0).all())

    def test_partial_weeks_and_month_boundary_do_not_double_count(self):
        dates = ["2026-01-01", "2026-03-01", "2026-04-15", "2026-04-16", "2026-04-19", "2026-05-01"]
        transactions = pd.DataFrame({
            "date": dates, "department": "Engineering", "amount_inr": [50, 50, 500, 1000, 200, 900],
            "transaction_status": ["posted", "posted", "posted", "posted", "pending", "posted"],
            "transaction_type": "expense",
        })
        bundle = {"pipeline": ConstantWeeklyModel(), "history_start": "2026-01-01",
                  "training_end": "2026-03-31", "departments": ("Engineering",),
                  "lags": LAGS, "windows": WINDOWS, "feature_schema": FEATURES}
        result = predict_budget(bundle, transactions, "Engineering", 1800, "2026-04-15")
        self.assertEqual(result["actual_to_date_inr"], 500)
        self.assertEqual(result["forecast_remaining_inr"], 1500)  # 15 days at 100 INR per day
        self.assertEqual(result["projected_expenses_inr"], 2000)
        self.assertEqual(result["projected_overspend_inr"], 200)
        self.assertEqual(result["projected_utilization_pct"], 111.11)
        self.assertEqual(result["risk_status"], "Projected overspend")
        final = predict_budget(bundle, transactions, "Engineering", 0, "2026-04-30")
        self.assertEqual(final["forecast_remaining_inr"], 0)
        self.assertEqual(final["actual_to_date_inr"], 1500)
        self.assertEqual(final["projected_overspend_inr"], 1500)
        self.assertIsNone(final["projected_utilization_pct"])

    def test_short_history_and_pretraining_cutoff_are_rejected(self):
        recent = self.transactions.loc[self.transactions["date"] >= pd.Timestamp("2026-08-01")]
        with self.assertRaisesRegex(ValueError, "complete weeks"):
            forecast_department_expenses(self.bundle, recent, "Engineering", "2026-08-15")
        with self.assertRaisesRegex(ValueError, "No expense history"):
            forecast_department_expenses(self.bundle, recent.iloc[:0], "Engineering", "2026-08-15")
        with self.assertRaisesRegex(ValueError, "predates model training"):
            forecast_department_expenses(self.bundle, self.transactions, "Engineering", "2025-08-15")
