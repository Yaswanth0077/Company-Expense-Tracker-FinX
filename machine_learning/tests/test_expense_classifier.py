"""Validate Phase 02 split and artifact behavior without training or networking."""

import itertools
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import joblib

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from catalog import EXPENSES, VENDOR_ROOTS
from expense_text import normalize_description, predict_expense
from phase2_data import ROOT, expense_splits, load_verified_datasets

SAMPLES = (
    "Monthly AWS EC2 hosting charges.",
    "Annual Adobe Creative Cloud renewal.",
    "Employee flight tickets for a client meeting.",
    "Office electricity bill for November.",
    "Purchase of five developer laptops.",
    "Digital advertising campaign payment.",
)


class ExpenseClassifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle_path = ROOT / "models" / "expense_classifier.joblib"
        cls.bundle = joblib.load(cls.bundle_path)
        cls.metrics = json.loads((ROOT / "reports" / "expense_classifier_metrics.json").read_text(encoding="utf-8"))

    def test_strict_split_integrity(self):
        datasets, metadata = load_verified_datasets()
        partitions, audit = expense_splits(datasets["transactions"], metadata)
        self.assertEqual(audit, self.metrics["splits"]["strict_partitions"])
        for left, right in itertools.combinations(partitions.values(), 2):
            self.assertLess(left["date"].max(), right["date"].min())
            for field in ("transaction_id", "normalized", "vendor"):
                self.assertTrue(set(left[field]).isdisjoint(right[field]), field)
        for part in partitions.values():
            self.assertEqual(set(part["category"]), set(EXPENSES))
            self.assertEqual(set(part["transaction_type"]), {"expense"})
            self.assertFalse(part["normalized"].str.contains("|".join(VENDOR_ROOTS), case=False).any())

    def test_artifact_loading_and_probability_scale(self):
        self.assertEqual(self.bundle["model_version"], self.metrics["model_version"])
        self.assertEqual(self.bundle["dataset_version"], self.metrics["dataset_version"])
        self.assertEqual(self.bundle["confidence_threshold"], self.metrics["confidence_rule"]["threshold"])
        classifier = self.bundle["calibrated"]
        self.assertEqual(list(classifier.classes_), self.metrics["labels"])
        self.assertEqual(classifier.method, "sigmoid")
        for probabilities in classifier.predict_proba(SAMPLES):
            self.assertTrue(all(0 <= value <= 1 for value in probabilities))
            self.assertAlmostEqual(float(probabilities.sum()), 1)

    def test_realistic_unfamiliar_descriptions(self):
        outcomes = [predict_expense(self.bundle, sample) for sample in SAMPLES]
        self.assertTrue(any(result["manual_review"] for result in outcomes))
        self.assertTrue(any(not result["manual_review"] for result in outcomes))
        for result in outcomes:
            self.assertIn(result["category"], set(EXPENSES) | {"unknown"})
            self.assertEqual(result["manual_review"], result["category"] == "unknown")
        for index, category in ((0, "Cloud and Infrastructure"), (3, "Rent and Utilities")):
            self.assertEqual(outcomes[index]["category"], category)

    def test_invalid_description(self):
        for invalid in ("", "  ", "?!", None, 12, [], {}):
            with self.subTest(value=invalid):
                result = predict_expense(self.bundle, invalid)
                self.assertEqual(result["reason"], "invalid_description")
                self.assertIsNone(result["confidence"])

    def test_low_confidence_and_out_of_vocabulary_fallback(self):
        result = predict_expense(self.bundle, "xtqvx qzzlm")
        self.assertEqual(result["reason"], "out_of_vocabulary")
        self.assertTrue(result["manual_review"])
        result = predict_expense(self.bundle, SAMPLES[1])
        self.assertEqual(result["reason"], "low_confidence")
        self.assertEqual(result["category"], "unknown")
        self.assertLess(result["confidence"], self.bundle["confidence_threshold"])
        result = predict_expense(dict(self.bundle, confidence_threshold=None), SAMPLES[0])
        self.assertEqual(result["reason"], "low_confidence")

    def test_predictions_reproduce_after_reload_and_without_network(self):
        with patch("socket.create_connection", side_effect=AssertionError("Unexpected network access")), \
             patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access")), \
             patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected DNS lookup")):
            second_load = joblib.load(self.bundle_path)
            for sample in SAMPLES:
                self.assertEqual(predict_expense(self.bundle, sample), predict_expense(second_load, sample))

    def test_normalization_preserves_financial_text(self):
        self.assertEqual(normalize_description("  AWS EC2 – 5 seats @ ₹1,250.50  "),
                         "aws ec2 5 seats inr 1250.50")
        self.assertEqual(normalize_description("Voucher 10400 | Annual editor renewal"),
                         "annual editor renewal")
