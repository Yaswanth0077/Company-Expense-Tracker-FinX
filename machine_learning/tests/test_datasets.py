"""Validate the generated CSVs and independently check deterministic generation."""

import csv
import hashlib
import json
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from catalog import DEPARTMENTS, EXPENSES, REVENUE
from generate_datasets import ANOMALIES, DEFAULT_OUTPUT, MONTHS, TRANSACTION_FIELDS, generate
from intents import PATTERNS


def read_rows(name):
    with (DEFAULT_OUTPUT / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


class DatasetValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.transactions = read_rows("corporate_transactions.csv")
        cls.budgets = read_rows("department_budgets.csv")
        cls.labels = read_rows("anomaly_ground_truth.csv")
        cls.intents = read_rows("financial_intents.csv")
        cls.metadata = json.loads((DEFAULT_OUTPUT / "dataset_metadata.json").read_text(encoding="utf-8"))

    def test_transaction_integrity(self):
        self.assertEqual(tuple(self.transactions[0]), TRANSACTION_FIELDS)
        self.assertTrue(29_000 <= len(self.transactions) <= 31_000)
        self.assertEqual(len({row["transaction_id"] for row in self.transactions}), len(self.transactions))
        calendar_months = {month.isoformat()[:7] for month in MONTHS}
        self.assertEqual({row["date"][:7] for row in self.transactions}, calendar_months)
        self.assertEqual({row["department"] for row in self.transactions}, set(DEPARTMENTS))
        self.assertEqual({row["category"] for row in self.transactions}, set(EXPENSES) | set(REVENUE))
        self.assertTrue(all(all(row.values()) for row in self.transactions))
        self.assertGreater(len({row["description"] for row in self.transactions}), 5_000)
        monthly_payroll = Counter()
        for row in self.transactions:
            self.assertEqual(date.fromisoformat(row["date"]).isoformat(), row["date"])
            self.assertIn(row["transaction_type"], ("expense", "income"))
            self.assertIn(row["category"], EXPENSES if row["transaction_type"] == "expense" else REVENUE)
            self.assertIn(row["department"], DEPARTMENTS)
            self.assertIn(row["transaction_status"], ("posted", "pending", "voided"))
            self.assertIn(row["payment_method"], ("NEFT", "UPI", "Corporate Card", "RTGS"))
            self.assertRegex(row["amount_inr"], r"^\d+\.\d{2}$")
            self.assertGreater(Decimal(row["amount_inr"]), 0)
            if row["category"] == "Payroll":
                monthly_payroll[row["date"][:7], row["department"]] += 1
        for (_, department), count in monthly_payroll.items():
            self.assertEqual(count, DEPARTMENTS[department][1])

    def test_budget_reconciliation(self):
        self.assertEqual(len(self.budgets), 192)
        actuals = defaultdict(Decimal)
        for row in self.transactions:
            if row["transaction_type"] == "expense" and row["transaction_status"] == "posted":
                actuals[row["date"][:7], row["department"]] += Decimal(row["amount_inr"])
        budget_keys = {(row["month"], row["department"]) for row in self.budgets}
        self.assertEqual(budget_keys, set(actuals))
        self.assertEqual({row["overspending_status"] for row in self.budgets}, {"over_budget", "within_budget"})
        for row in self.budgets:
            self.assertTrue(all(row.values()))
            for key in ("allocated_budget_inr", "actual_expenses_inr", "remaining_budget_inr", "utilization_pct"):
                self.assertRegex(row[key], r"^-?\d+\.\d{2}$")
            actual = actuals[row["month"], row["department"]]
            allocated = Decimal(row["allocated_budget_inr"])
            self.assertGreater(allocated, 0)
            self.assertEqual(actual, Decimal(row["actual_expenses_inr"]))
            self.assertEqual(allocated - actual, Decimal(row["remaining_budget_inr"]))
            self.assertEqual((100 * actual / allocated).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP),
                             Decimal(row["utilization_pct"]))
            self.assertEqual(row["overspending_status"], "over_budget" if actual > allocated else "within_budget")

    def test_anomaly_ground_truth(self):
        expenses = {row["transaction_id"]: row for row in self.transactions if row["transaction_type"] == "expense"}
        self.assertEqual(len(expenses), len(self.labels))
        self.assertEqual(set(expenses), {row["transaction_id"] for row in self.labels})
        self.assertEqual(set(self.labels[0]), {"transaction_id", "is_anomaly", "anomaly_type"})
        self.assertEqual({row["anomaly_type"] for row in self.labels}, set(ANOMALIES) | {"none"})
        kinds = Counter()
        normal_amounts, flagged_amounts = [], []
        keys = [key for key in TRANSACTION_FIELDS if key != "transaction_id"]
        normal_signatures = {
            tuple(expenses[row["transaction_id"]][key] for key in keys)
            for row in self.labels if row["is_anomaly"] == "0"
        }
        for label in self.labels:
            self.assertTrue(all(label.values()))
            row = expenses[label["transaction_id"]]
            kind = label["anomaly_type"]
            kinds[kind] += 1
            self.assertEqual(label["is_anomaly"], "0" if kind == "none" else "1")
            amount = Decimal(row["amount_inr"])
            if kind == "none":
                normal_amounts.append(amount)
                continue
            flagged_amounts.append(amount)
            self.assertEqual(row["transaction_status"], "posted")
            if kind == "duplicate_payment":
                self.assertIn(tuple(row[key] for key in keys), normal_signatures)
        self.assertTrue(0.02 <= len(flagged_amounts) / len(expenses) <= 0.03)
        self.assertTrue(all(kinds[kind] == 144 for kind in ANOMALIES))
        low, high = min(normal_amounts), max(normal_amounts)
        self.assertGreater(sum(low <= amount <= high for amount in flagged_amounts), len(flagged_amounts) * 0.8)

    def test_intents_and_holdouts(self):
        self.assertEqual(len(self.intents), 2028)
        self.assertEqual(len({row["question"] for row in self.intents}), len(self.intents))
        families = defaultdict(set)
        balance = Counter()
        for row in self.intents:
            self.assertTrue(all(row.values()))
            self.assertIn(row["intent"], PATTERNS)
            families[row["paraphrase_family"]].add(row["split"])
            balance[row["intent"], row["split"]] += 1
        self.assertEqual(len(families), 78)
        self.assertTrue(all(len(splits) == 1 for splits in families.values()))
        for intent in PATTERNS:
            for split, expected in {"train": 104, "validation": 26, "test": 26}.items():
                self.assertEqual(balance[intent, split], expected)

    def test_chronological_and_vendor_splits(self):
        periods = self.metadata["splits"]["chronological"]
        vendors = self.metadata["splits"]["transaction_nlp"]
        vendor_sets = {split: set(group["vendor_group"]) for split, group in vendors.items()}
        texts = defaultdict(set)
        for row in self.transactions:
            date_groups = [split for split, period in periods.items()
                           if period["start"] <= row["date"] <= period["end"]]
            self.assertEqual(len(date_groups), 1)
            matches = [split for split, names in vendor_sets.items() if row["vendor"] in names]
            self.assertEqual(len(matches), 1)
            texts[row["description"]].add(matches[0])
        self.assertTrue(all(len(matches) == 1 for matches in texts.values()))
        self.assertEqual(sum(period["transaction_rows"] for period in periods.values()), len(self.transactions))
        self.assertEqual(sum(group["transaction_rows"] for group in vendors.values()), len(self.transactions))
        self.assertEqual(len({group["description_family"] for group in vendors.values()}), 3)

    def test_metadata_and_reproducibility(self):
        self.assertEqual(self.metadata["row_counts"], {
            "corporate_transactions.csv": len(self.transactions),
            "department_budgets.csv": len(self.budgets),
            "anomaly_ground_truth.csv": len(self.labels),
            "financial_intents.csv": len(self.intents),
        })
        for name, digest in self.metadata["sha256"].items():
            self.assertEqual(hashlib.sha256((DEFAULT_OUTPUT / name).read_bytes()).hexdigest(), digest)
        seed = self.metadata["seed"]
        with tempfile.TemporaryDirectory() as location:
            destination = Path(location)
            generate(destination, seed)
            for name in (*self.metadata["sha256"], "dataset_metadata.json"):
                self.assertEqual((DEFAULT_OUTPUT / name).read_bytes(), (destination / name).read_bytes(), name)
            different = generate(destination, seed + 1)
            self.assertTrue(all(different["sha256"][name] != digest
                                for name, digest in self.metadata["sha256"].items()))


if __name__ == "__main__":
    unittest.main()
