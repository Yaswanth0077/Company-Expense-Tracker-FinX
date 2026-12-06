"""Verify Phase 03 chronology, point-in-time features, and offline inference."""

import json
import math
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from anomaly_features import FEATURES, BehaviorHistory, predict_anomaly, transform_expenses
from phase2_data import ROOT, load_verified_datasets
from train_anomaly_detector import chronological_expenses, fit_model


def expense(day, amount=100, **changes):
    return {"date": day, "amount_inr": amount, "transaction_type": "expense",
            "department": "Sales", "category": "Travel and Transportation",
            "vendor": "Fictional Vendor", **changes}


class AnomalyDetectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = ROOT / "models" / "anomaly_detector.joblib"
        cls.bundle = joblib.load(cls.path)
        cls.metrics = json.loads((ROOT / "reports" / "anomaly_detector_metrics.json").read_text(encoding="utf-8"))

    def test_chronological_split_integrity(self):
        datasets, metadata = load_verified_datasets()
        partitions = chronological_expenses(datasets["transactions"], metadata)
        self.assertEqual(sum(map(len, partitions.values())), len(datasets["anomalies"]))
        for split, rows in partitions.items():
            bounds = self.metrics["splits"][split]
            self.assertTrue(rows["date"].between(bounds["start"], bounds["end"]).all())
            self.assertTrue(rows["transaction_type"].eq("expense").all())
            self.assertEqual(len(rows), bounds["expense_rows"])
        train_ids, validation_ids, test_ids = [set(rows["transaction_id"]) for rows in partitions.values()]
        self.assertTrue(train_ids.isdisjoint(validation_ids | test_ids))
        self.assertTrue(validation_ids.isdisjoint(test_ids))

    def test_history_excludes_same_day_and_future(self):
        rows = pd.DataFrame([expense("2025-01-01"), expense("2025-01-01", 100_000),
                             expense("2025-01-02"), expense("2025-01-10", 12)])
        features = transform_expenses(rows)
        modified = rows.copy()
        modified.at[1, "amount_inr"] = 600_000
        modified.at[3, "amount_inr"] = 8_000_000
        pd.testing.assert_series_equal(features.loc[0], transform_expenses(modified).loc[0])
        pd.testing.assert_series_equal(features.loc[2], transform_expenses(rows.iloc[:3]).loc[2])
        self.assertEqual(features.at[0, "dept_prior_count"], 0)
        self.assertEqual(features.at[1, "dept_count_7d"], 0)
        self.assertEqual(features.at[2, "dept_count_7d"], 2)
        self.assertEqual(features.at[2, "dept_spend_30d"], 100_100)
        self.assertEqual(features.at[3, "dept_count_7d"], 0)
        self.assertEqual(features.at[2, "potential_duplicate_7d"], 1)
        self.assertEqual(features.at[3, "potential_duplicate_7d"], 0)

    def test_schema_excludes_labels_and_ids(self):
        record = expense("2025-01-01")
        frame = pd.DataFrame([record])
        altered = frame.assign(transaction_id="fake", is_anomaly=1, anomaly_type="duplicate_payment")
        pd.testing.assert_frame_equal(transform_expenses(frame), transform_expenses(altered))
        self.assertEqual(tuple(self.bundle["feature_schema"]), FEATURES)

    def test_artifact_and_synthetic_scenarios(self):
        self.assertEqual(self.bundle["model_version"], self.metrics["model_version"])
        self.assertEqual(self.bundle["dataset_version"], self.metrics["dataset_version"])
        self.assertEqual(self.bundle["risk_thresholds"], self.metrics["risk_thresholds"])
        self.assertEqual(self.bundle["reference_through"], self.metrics["splits"]["train"]["end"])
        predictions = {}
        for sample in self.metrics["sample_predictions"]:
            history = BehaviorHistory() if sample["scenario"] == "Cold start" else None
            result = predict_anomaly(self.bundle, sample["transaction"], history)
            self.assertTrue(math.isfinite(result["anomaly_score"]))
            self.assertTrue(0 < result["anomaly_score"] < 1)
            self.assertEqual(result["anomaly_score"], sample["anomaly_score"])
            self.assertEqual(result["anomaly_flag"], result["risk_level"] in {"High", "Critical"})
            predictions[sample["scenario"]] = result
        normal = predictions["Routine cloud bill"]
        self.assertFalse(normal["anomaly_flag"])
        large = predictions["Unusually large cloud bill"]
        self.assertGreater(large["anomaly_score"], normal["anomaly_score"])
        self.assertTrue(any("historical" in text for text in large["supporting_indicators"]))
        repeat = predictions["Potential repeat payment"]
        self.assertTrue(any("prior day" in text for text in repeat["supporting_indicators"]))
        self.assertIn("Compare both invoices", repeat["recommended_review_action"])
        unseen = predictions["First payment to a new vendor"]
        self.assertTrue(any("no earlier" in text for text in unseen["supporting_indicators"]))
        cold = predictions["Cold start"]
        self.assertTrue(any("Fewer than five" in text for text in cold["supporting_indicators"]))

    def test_invalid_input_and_safe_missing_categories(self):
        for record in (None, {}, expense("invalid"), expense("2026-04-01", -1),
                       expense("2026-04-01", float("inf")), expense("2026-04-01", None),
                       expense("2026-04-01", True), expense("2026-04-01", transaction_type="income"),
                       expense("2026-03-31")):
            with self.subTest(record=record), self.assertRaises(ValueError):
                predict_anomaly(self.bundle, record)
        result = predict_anomaly(self.bundle, {"date": "2026-04-01", "amount_inr": 100})
        self.assertTrue(math.isfinite(result["anomaly_score"]))
        self.assertFalse(any("Vendor has no" in text for text in result["supporting_indicators"]))

    def test_reproducible_reload_without_network(self):
        item = self.metrics["sample_predictions"][0]["transaction"]
        with patch("socket.create_connection", side_effect=AssertionError("Unexpected network access")), \
             patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access")), \
             patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS lookup")):
            reloaded = joblib.load(self.path)
            self.assertEqual(predict_anomaly(self.bundle, item), predict_anomaly(reloaded, item))

    def test_reproducible_fitting(self):
        dataset, _ = load_verified_datasets()
        transactions = dataset["transactions"]
        sample = transactions.loc[transactions["transaction_type"].eq("expense")].head(700)
        features = transform_expenses(sample)
        config = {"n_estimators": 20, "max_samples": 256, "max_features": 1.0}
        first, _ = fit_model(features.iloc[:600], config)
        second, _ = fit_model(features.iloc[:600], config)
        np.testing.assert_array_equal(first.score_samples(features.iloc[600:]),
                                      second.score_samples(features.iloc[600:]))
