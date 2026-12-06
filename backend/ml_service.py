"""Load deployment-owned artifacts and expose local inference for FastAPI."""

import hashlib
import json
import logging
import sys
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path

import joblib
import pandas as pd
from fastapi import HTTPException

ML_ROOT = Path(__file__).resolve().parents[1] / "machine_learning"
sys.path.insert(0, str(ML_ROOT / "scripts"))

from anomaly_features import describe_anomaly, transform_expenses
from expense_forecast import forecast_department_expenses, predict_budget
from expense_text import predict_expense
from finx_analyst import AuthorizedLedger, FinXAnalyst

ARTIFACTS = {
    "expense_classifier": ("pipeline", "calibrated", "confidence_threshold"),
    "anomaly_detector": ("pipeline", "feature_schema", "risk_thresholds", "reference_through"),
    "expense_forecaster": ("pipeline", "feature_schema", "departments", "training_end"),
    "intent_classifier": ("pipeline", "confidence_threshold"),
}
REPORT_FIELDS = {
    "expense_classifier": ("selected_model", "comparison", "test", "confidence_rule"),
    "anomaly_detector": ("selected_parameters", "validation", "test", "baseline", "risk_thresholds"),
    "expense_forecaster": ("selected_model", "validation", "test", "test_naive_baseline", "test_by_horizon"),
    "intent_classifier": ("model", "validation", "test", "confidence_threshold"),
}
LOG = logging.getLogger(__name__)


class MLService:
    def __init__(self, root=ML_ROOT):
        self.models = {}
        self.reports = {}
        for name, required in ARTIFACTS.items():
            try:
                path = root / "models" / f"{name}.joblib"
                bundle = joblib.load(path)
                if not set(required).issubset(bundle) or bundle["sklearn_version"] != version("scikit-learn"):
                    raise ValueError("Missing artifact fields or incompatible scikit-learn version.")
                self.models[name] = bundle
            except Exception:
                LOG.warning("Local artifact unavailable: %s", name, exc_info=True)
                continue
            try:
                report = json.loads((root / "reports" / f"{name}_metrics.json").read_text(encoding="utf-8"))
                if any(report[key] != bundle[key] for key in ("model_version", "dataset_version")):
                    raise ValueError("Evaluation report version does not match the artifact.")
                self.reports[name] = {
                    **{key: report[key] for key in ("model_version", "dataset_version")},
                    **{key: report[key] for key in REPORT_FIELDS[name]},
                }
            except Exception:
                LOG.warning("Evaluation report unavailable: %s", name, exc_info=True)
        self.demo = None
        try:
            directory = root / "datasets"
            metadata = json.loads((directory / "dataset_metadata.json").read_text(encoding="utf-8"))
            frames = []
            for name in ("corporate_transactions.csv", "department_budgets.csv"):
                path = directory / name
                if hashlib.sha256(path.read_bytes()).hexdigest() != metadata["sha256"][name]:
                    raise ValueError("Synthetic dataset checksum mismatch.")
                frames.append(pd.read_csv(path))
            transactions, budgets = frames
            self.demo = AuthorizedLedger(transactions, budgets, "demo", metadata["date_range"]["start"],
                                         metadata["date_range"]["end"], tuple(sorted(budgets["department"].unique())))
        except Exception:
            LOG.warning("Synthetic corporate ledger unavailable.", exc_info=True)

    def require(self, name):
        if name not in self.models:
            raise HTTPException(503, f"The local {name.replace('_', ' ')} is unavailable.")
        return self.models[name]

    def demo_ready(self):
        return self.demo is not None and all(name in self.models and name in self.reports for name in ARTIFACTS)

    def demo_ledger(self):
        if self.demo is None:
            raise HTTPException(503, "The verified synthetic corporate ledger is unavailable.")
        from demo_session import effective_ledger
        return effective_ledger(self.demo)

    def metrics(self):
        return {"evaluation_data": "synthetic", "models": {
            name: {"model_available": name in self.models, "metrics_available": name in self.reports,
                   "metrics": self.reports.get(name)} for name in ARTIFACTS
        }}

    def classify_expense(self, description):
        return predict_expense(self.require("expense_classifier"), description)

    def analyst(self, *, corporate_demo=False):
        return FinXAnalyst(self.require("intent_classifier"),
                           forecaster=self.models.get("expense_forecaster") if corporate_demo else None,
                           anomaly_detector=self.models.get("anomaly_detector") if corporate_demo else None)

    def demo_forecast(self, department, cutoff):
        if pd.Timestamp(cutoff) > self.demo.as_of:
            raise ValueError("Forecast cutoff exceeds observed synthetic history.")
        bundle = self.require("expense_forecaster")
        ledger = self.demo_ledger()
        records = ledger.records.loc[ledger.records["department"].eq(department)].copy()
        records["amount_inr"] = records["amount_inr"].astype(float)
        return forecast_department_expenses(bundle, records, department, cutoff).to_dict("records")

    def demo_budget(self, department, cutoff):
        bundle = self.require("expense_forecaster")
        ledger = self.demo_ledger()
        month = cutoff.strftime("%Y-%m")
        budgets = ledger.budgets
        budget = budgets.loc[budgets["department"].eq(department) & budgets["month"].eq(month),
                             "allocated_budget_inr"]
        if budget.empty:
            raise HTTPException(404, "No synthetic budget exists for that department and month.")
        records = ledger.records.loc[ledger.records["department"].eq(department)].copy()
        records["amount_inr"] = records["amount_inr"].astype(float)
        return predict_budget(bundle, records, department, budget.iloc[0], cutoff)

    def demo_anomalies(self, department, start, end, limit):
        if pd.Timestamp(end) > self.demo.as_of:
            raise HTTPException(422, "Anomaly cutoff exceeds observed synthetic history.")
        model = self.require("anomaly_detector")
        ledger = self.demo_ledger()
        if start <= pd.Timestamp(model["reference_through"]):
            raise HTTPException(422, "Select a period after the anomaly detector's training cutoff.")
        rows = ledger.records
        history = rows.loc[rows["date"].le(end) & rows["transaction_type"].eq("expense")].reset_index(drop=True)
        if history.empty:
            return {"scored": 0, "flagged": 0, "transactions": []}
        features = transform_expenses(history)
        selected = history["date"].between(start, end)
        if department is not None:
            selected &= history["department"].eq(department)
        selected &= history["transaction_status"].eq("posted")
        entries = features.loc[history.index[selected], list(model["feature_schema"])].copy()
        if entries.empty:
            return {"scored": 0, "flagged": 0, "transactions": []}
        scores = -model["pipeline"].score_samples(entries)
        thresholds = model["risk_thresholds"]
        entries["score"] = scores
        flagged = entries.loc[entries["score"].ge(thresholds["High"])].nlargest(limit, "score")
        results = []
        for index, row in flagged.iterrows():
            record = history.loc[index]
            results.append({"transaction_id": record["transaction_id"], "date": record["date"].date(),
                            "amount_inr": record["amount_inr"], "category": record["category"],
                            **describe_anomaly(row, float(row["score"]), thresholds)})
        return {"scored": len(entries), "flagged": int((scores >= thresholds["High"]).sum()),
                "transactions": results, "score_interpretation": "Model unusualness score for review."}


@lru_cache(maxsize=1)
def get_ml_service():
    # Fixed repository paths only. These Joblib files are trusted deployment assets.
    return MLService()
