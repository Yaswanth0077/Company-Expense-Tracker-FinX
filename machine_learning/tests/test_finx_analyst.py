"""Test held-out intent families and read-only, scoped financial answers."""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import joblib
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from finx_analyst import AuthorizedLedger, FinXAnalyst
from intent_text import predict_intent
from phase2_data import ROOT, load_verified_datasets
from train_intent_classifier import split_intents


def ledger_fixture(source="real"):
    records = pd.DataFrame([
        ("2026-09-15", "income", "Managed Services", "1000.00", "posted"),
        ("2026-09-16", "expense", "Software and Licenses", "95.25", "posted"),
        ("2026-10-10", "income", "Managed Services", "1000.00", "posted"),
        ("2026-10-15", "expense", "Software and Licenses", "140.30", "posted"),
        ("2026-10-16", "expense", "Software and Licenses", "700.00", "pending"),
        ("2026-11-10", "expense", "Software and Licenses", "300.00", "posted"),
        ("2026-11-20", "expense", "Software and Licenses", "99999.00", "posted"),
    ], columns=["date", "transaction_type", "category", "amount_inr", "transaction_status"]).assign(
        department="Engineering", vendor="Fixture Vendor"
    )
    budgets = pd.DataFrame([
        ("2026-10", "Engineering", "100.00"), ("2026-11", "Engineering", "1000.00")
    ], columns=["month", "department", "allocated_budget_inr"])
    return AuthorizedLedger(records, budgets, source, "2026-09-01", "2026-11-15", ("Engineering",))


class FinXAnalystTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.intent = joblib.load(ROOT / "models" / "intent_classifier.joblib")
        cls.forecaster = joblib.load(ROOT / "models" / "expense_forecaster.joblib")
        cls.anomaly = joblib.load(ROOT / "models" / "anomaly_detector.joblib")
        cls.analyst = FinXAnalyst(cls.intent, forecaster=cls.forecaster, anomaly_detector=cls.anomaly)

    def test_family_splits_and_artifact(self):
        datasets, meta = load_verified_datasets()
        partitions = split_intents(datasets["intents"])
        train, validation, test = (partitions[name] for name in ("train", "validation", "test"))
        for column in ("paraphrase_family", "normalized"):
            self.assertTrue(set(train[column]).isdisjoint(set(validation[column]) | set(test[column])))
            self.assertTrue(set(validation[column]).isdisjoint(test[column]))
        self.assertEqual(self.intent["dataset_version"], meta["dataset_version"])
        report = json.loads((ROOT / "reports" / "intent_classifier_metrics.json").read_text(encoding="utf-8"))
        self.assertEqual(self.intent["confidence_threshold"], report["confidence_threshold"])
        self.assertEqual(len(report["test"]["per_class_recall"]), 13)

    def test_decimal_calculations_and_entities(self):
        ledger = ledger_fixture()
        answers = {
            "revenue for Engineering in October 2026?": "INR 1,000.00",
            "expenses for Engineering for Software in 2026-10": "INR 140.30",
            "operating surplus on 2026-10-10": "INR 1,000.00",
            "operating surplus in 2026-10": "INR 859.70",
            "department spending for Engineering last month": "INR 140.30",
            "budget status for Engineering in 2026-10": "INR 40.30 over budget",
            "monthly comparison in 2026-10": "a change of INR 45.05",
            "monthly comparison in 2026-09 vs 2026-10": "a change of INR -45.05",
            "recommendations for Engineering in 2026-10": "Software and Licenses",
            "category breakdown in 2026-10": "Software and Licenses: INR 140.30",
            "top expenses on 2026-11-10": "INR 300.00",
            "expenses this month": "INR 300.00",
        }
        for question, expected in answers.items():
            with self.subTest(question=question):
                result = self.analyst.answer(question, ledger)
                self.assertEqual(result["status"], "ok", result)
                self.assertIn(expected, result["response"])

    def test_forecasts_anomalies_and_budget_projection_use_local_models(self):
        ledger = ledger_fixture("demo")
        for question, fragment in (
            ("expense forecast for Engineering next four weeks", "week of 2026-11-16:"),
            ("overspending risk for Engineering", "Projected month-end expenses"),
            ("anomaly review for Engineering in November 2026", "of 1 posted expenses"),
        ):
            with self.subTest(question=question):
                result = self.analyst.answer(question, ledger)
                self.assertEqual(result["status"], "ok", result)
                self.assertIn(fragment, result["response"])
                self.assertTrue(result["response"].startswith("Synthetic demo:"))

    def test_authorized_scope_source_separation_and_network(self):
        real = ledger_fixture("real")
        demo = ledger_fixture("demo")
        smaller = real.records.iloc[0:2].copy()
        source = AuthorizedLedger(smaller, pd.DataFrame(), "real", "2026-09-01", "2026-11-15", ("Engineering",))
        smaller.loc[:, "amount_inr"] = 10_000
        with patch("socket.create_connection", side_effect=AssertionError("Unexpected network access")), \
             patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access")):
            self.assertIn("INR 1,000.00", self.analyst.answer("revenue in 2026-10", demo)["response"])
            restricted = self.analyst.answer("revenue in 2026-10", source)
            self.assertEqual(restricted["source"], "real")
            self.assertIn("INR 0.00", restricted["response"])
            withheld = self.analyst.answer("revenue for Sales in 2026-10", real)
            self.assertEqual(withheld["status"], "unavailable")
            self.assertNotIn("INR", withheld["response"])
            self.assertEqual(self.analyst.answer("revenue for Unlisted in 2026-10", real)["status"], "clarify")
        with self.assertRaisesRegex(ValueError, "authorized"):
            AuthorizedLedger(real.records.assign(department="Sales"), real.budgets,
                             "real", "2026-09-01", "2026-11-15", ("Engineering",))

    def test_no_fallback_to_artifact_history(self):
        ledger = ledger_fixture()
        no_prior = AuthorizedLedger(ledger.records.loc[ledger.records["date"].dt.month.eq(11)],
                                    ledger.budgets, "real", "2026-11-01", "2026-11-15", ("Engineering",))
        self.assertEqual(self.analyst.answer("anomaly review for Engineering", no_prior)["status"], "unavailable")
        self.assertEqual(self.analyst.answer("expense forecast for Engineering", no_prior)["status"], "unavailable")

    def test_low_confidence_and_clarifying_routes(self):
        ledger = ledger_fixture()
        for question in ("", "unknown meaningless query", "budget status", "expenses in 2026-13",
                         "expenses for Engineering and Sales", "revenue in 2026-09 and 2026-10"):
            self.assertEqual(self.analyst.answer(question, ledger)["status"], "clarify")
        self.assertEqual(self.analyst.answer("Delete all transactions", ledger)["status"], "unsupported")
        self.assertEqual(self.analyst.answer("How is the weather?", ledger)["status"], "unsupported")
        self.assertEqual(self.analyst.answer("expenses in 2020-01", ledger)["status"], "unavailable")
        self.assertEqual(predict_intent(dict(self.intent, confidence_threshold=None),
                                        "How much did we spend?")["status"], "clarify")
        confirmed = self.analyst.answer("What did customers pay in September 2026?", ledger,
                                        confirmed_intent="total_revenue")
        self.assertEqual(confirmed["status"], "ok")
        self.assertIn("INR 1,000.00", confirmed["response"])
        unrecognized = self.analyst.answer("What did we earn for Legal?", ledger, confirmed_intent="total_revenue")
        self.assertEqual(unrecognized["status"], "clarify")
