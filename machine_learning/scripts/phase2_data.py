"""Verify Phase 01 files and construct disjoint expense-classification splits."""

import hashlib
import json
from pathlib import Path

import pandas as pd

from expense_text import normalize_description

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "transactions": "corporate_transactions.csv",
    "budgets": "department_budgets.csv",
    "anomalies": "anomaly_ground_truth.csv",
    "intents": "financial_intents.csv",
}
SPLITS = ("train", "validation", "test")


def load_verified_datasets(directory=ROOT / "datasets"):
    metadata = json.loads((directory / "dataset_metadata.json").read_text(encoding="utf-8"))
    frames = {}
    for key, name in FILES.items():
        path = directory / name
        if hashlib.sha256(path.read_bytes()).hexdigest() != metadata["sha256"][name]:
            raise ValueError(f"Dataset checksum mismatch: {name}")
        frame = pd.read_csv(path)
        if len(frame) != metadata["row_counts"][name] or frame.isna().any().any():
            raise ValueError(f"Dataset row count or null check failed: {name}")
        frames[key] = frame
    frames["transactions"]["date"] = pd.to_datetime(frames["transactions"]["date"], format="%Y-%m-%d")
    return frames, metadata


def expense_splits(transactions, metadata):
    expenses = transactions.loc[transactions["transaction_type"].eq("expense")].copy()
    expenses["normalized"] = expenses["description"].map(normalize_description)
    if expenses["normalized"].eq("").any():
        raise ValueError("An expense has no usable description after normalization.")
    periods = metadata["splits"]["chronological"]
    groups = metadata["splits"]["transaction_nlp"]
    splits = {}
    audit = {}
    for split in SPLITS:
        period = periods[split]
        date_mask = expenses["date"].between(period["start"], period["end"])
        vendor_mask = expenses["vendor"].isin(groups[split]["vendor_group"])
        splits[split] = expenses.loc[date_mask & vendor_mask].copy()
        audit[split] = {"chronological_expenses": int(date_mask.sum()),
                        "intersection_rows": len(splits[split])}

    # Remove a shared normalized description from every partition, independent of its label.
    membership = pd.concat(
        [frame["normalized"].drop_duplicates() for frame in splits.values()], ignore_index=True
    )
    shared = set(membership[membership.duplicated()])
    for split, frame in splits.items():
        kept = frame.loc[~frame["normalized"].isin(shared)].copy()
        splits[split] = kept
        audit[split].update(
            rows=len(kept), cross_split_rows_removed=len(frame) - len(kept),
            unique_descriptions=kept["normalized"].nunique(), vendors=kept["vendor"].nunique(),
        )
        if set(kept["category"]) != set(expenses["category"]):
            raise ValueError(f"The strict {split} split is missing at least one expense class.")
    return splits, audit
