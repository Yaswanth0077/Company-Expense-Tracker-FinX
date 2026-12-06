"""Fit an unsupervised Isolation Forest and evaluate chronological synthetic holdouts."""

import argparse
import json
import platform
import time
from copy import deepcopy
from datetime import date, timedelta
from importlib.metadata import version

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import IsolationForest
from sklearn.metrics import (
    average_precision_score, confusion_matrix, f1_score, fbeta_score, precision_recall_curve,
    precision_score, recall_score, roc_auc_score, roc_curve,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from anomaly_features import CATEGORICAL, FEATURES, NUMERIC, BehaviorHistory, predict_anomaly, transform_expenses
from phase2_data import ROOT, SPLITS, load_verified_datasets

MODEL_VERSION = "3.0.0"
SEED = 42
ALERT_BUDGET = 0.05
REVIEW_FRACTION = 0.02
CONFIGURATIONS = (
    {"n_estimators": 100, "max_samples": 256, "max_features": 1.0},
    {"n_estimators": 150, "max_samples": 512, "max_features": 1.0},
    {"n_estimators": 150, "max_samples": 512, "max_features": 0.7},
    {"n_estimators": 200, "max_samples": 1024, "max_features": 0.85},
)


def chronological_expenses(transactions, metadata):
    expenses = transactions.loc[transactions["transaction_type"].eq("expense")].copy()
    periods = metadata["splits"]["chronological"]
    partitions = {
        name: expenses.loc[expenses["date"].between(periods[name]["start"], periods[name]["end"])].copy()
        for name in SPLITS
    }
    if (not all(len(partition) for partition in partitions.values())
            or sum(len(partition) for partition in partitions.values()) != len(expenses)
            or any(partitions[left]["date"].max() >= partitions[right]["date"].min()
                   for left, right in zip(SPLITS, SPLITS[1:]))):
        raise ValueError("Expense chronology has empty, overlapping or incomplete partitions.")
    return partitions


def fit_model(features, config):
    preprocess = ColumnTransformer([
        ("categorical", OneHotEncoder(handle_unknown="ignore", sparse_output=False), list(CATEGORICAL)),
        ("numeric", "passthrough", list(NUMERIC)),
    ])
    pipeline = Pipeline([
        ("features", preprocess),
        ("forest", IsolationForest(**config, contamination="auto", random_state=SEED, n_jobs=1)),
    ])
    started = time.perf_counter()
    pipeline.fit(features)
    return pipeline, time.perf_counter() - started


def fit_baseline(train):
    """Fit median and IQR of log amount by department and category, with a pooled fallback."""
    def summary(values):
        lo, median, hi = np.quantile(values, [0.25, 0.5, 0.75])
        return float(median), float(max(hi - lo, 0.1))

    groups = train.groupby(list(CATEGORICAL))["log_amount"]
    return {
        "fallback": summary(train["log_amount"]),
        "groups": {key: summary(values) for key, values in groups if len(values) >= 20},
    }


def baseline_scores(features, baseline):
    result = []
    for row in features.itertuples(index=False):
        median, iqr = baseline["groups"].get((row.department, row.category), baseline["fallback"])
        result.append(abs(row.log_amount - median) / iqr)
    return np.asarray(result)


def score_metrics(labels, scores, threshold):
    expected = np.asarray(labels["is_anomaly"])
    reviewed = scores >= threshold
    matrix = confusion_matrix(expected, reviewed, labels=[0, 1])
    tn, fp, fn, tp = (int(value) for value in matrix.ravel())
    limit = max(1, int(np.ceil(REVIEW_FRACTION * len(scores))))
    # Stable chronological row order resolves tied scores at the review limit.
    top = np.argsort(-scores, kind="stable")[:limit]
    by_type = {}
    for kind in sorted(set(labels["anomaly_type"]) - {"none"}):
        mask = labels["anomaly_type"].to_numpy() == kind
        by_type[kind] = {"flagged": int(reviewed[mask].sum()), "count": int(mask.sum()),
                         "detection_rate": float(reviewed[mask].mean())}
    return {
        "precision": precision_score(expected, reviewed, zero_division=0),
        "recall": recall_score(expected, reviewed, zero_division=0),
        "f1": f1_score(expected, reviewed, zero_division=0),
        "f2": fbeta_score(expected, reviewed, beta=2, zero_division=0),
        "roc_auc": roc_auc_score(expected, scores),
        "average_precision": average_precision_score(expected, scores),
        "confusion_matrix": matrix.tolist(), "false_positives": fp, "false_negatives": fn,
        "true_positives": tp, "true_negatives": tn, "alerts": int(reviewed.sum()),
        "alert_fraction": float(reviewed.mean()), "review_limit": limit,
        "precision_at_review_limit": float(expected[top].mean()), "by_anomaly_type": by_type,
    }


def select_threshold(labels, scores):
    """Maximize F2 under a validation workload cap, without splitting tied scores."""
    expected = np.asarray(labels["is_anomaly"])
    cap = int(ALERT_BUDGET * len(scores))
    order = np.argsort(-scores, kind="stable")
    ordered = scores[order]
    cumulative = np.cumsum(expected[order])
    thresholds = np.flatnonzero(np.r_[ordered[:-1] != ordered[1:], True]) + 1
    options = thresholds[thresholds <= cap]
    if not len(options):
        return float(np.nextafter(ordered[0], np.inf))
    f2 = 5 * cumulative[options - 1] / (4 * expected.sum() + options)
    return float(ordered[options[int(np.argmax(f2))] - 1])


def risk_thresholds(validation_scores, high):
    # Reserve Critical for the highest-scoring roughly 0.5% of validation records.
    critical = max(float(np.quantile(validation_scores, 0.995)), float(np.nextafter(high, np.inf)))
    medium = min(float(np.quantile(validation_scores, 0.90)), float(np.nextafter(high, -np.inf)))
    return {"Medium": medium, "High": high, "Critical": critical}


def evaluate_labels(ground_truth, partition, features):
    rows = partition.loc[features.index, ["transaction_id"]]
    labels = rows.join(ground_truth, on="transaction_id", validate="one_to_one")
    if labels[["is_anomaly", "anomaly_type"]].isna().any().any():
        raise ValueError("Some expenses have no anomaly ground truth.")
    return labels


def timed_predictions(bundle, rows, history):
    first_day = rows.loc[rows["date"].eq(rows["date"].min())]
    samples = first_day.sample(min(len(first_day), 100), random_state=SEED).to_dict("records")
    predict_anomaly(bundle, samples[0], history)
    timings = []
    for row in samples:
        started = time.perf_counter_ns()
        predict_anomaly(bundle, row, history)
        timings.append((time.perf_counter_ns() - started) / 1e6)
    return {"median_ms": float(np.median(timings)), "p95_ms": float(np.quantile(timings, 0.95)),
            "requests": len(samples), "history": "rolling snapshot at the end of validation"}


def sample_predictions(bundle, training_rows):
    history = bundle["reference_history"]
    as_of = date.fromordinal(history.last_day) + timedelta(days=1)
    recent = training_rows.loc[training_rows["date"] >= pd.Timestamp(as_of - timedelta(days=5))]
    source = recent.loc[recent["category"].eq("Software and Licenses")].iloc[0]
    payment = {key: source[key] for key in ("department", "category", "vendor", "amount_inr")}
    base = {"date": as_of.isoformat(), "department": "IT Infrastructure",
            "category": "Cloud and Infrastructure", "vendor": "Cindervale Bridge", "amount_inr": 9_500.00}
    scenarios = {
        "Routine cloud bill": (base, history),
        "Unusually large cloud bill": (dict(base, amount_inr=850_000.00), history),
        "Potential repeat payment": (dict(payment, date=as_of.isoformat()), history),
        "First payment to a new vendor": (dict(base, vendor="Fictional Northwind Billing"), history),
        "Cold start": (base, BehaviorHistory()),
    }
    return [{"scenario": name, "transaction": row, **predict_anomaly(bundle, row, reference)}
            for name, (row, reference) in scenarios.items()]


def _save(fig, output, name):
    fig.tight_layout()
    fig.savefig(output / f"anomaly_{name}.png", dpi=150, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def plot_evaluation(output, rows, scores, baseline, threshold, forest_metrics, baseline_metrics):
    sns.set_theme(style="whitegrid", palette="colorblind")
    expected = rows["is_anomaly"]
    view = rows.assign(score=scores, flagged=scores >= threshold,
                       label=expected.map({0: "Normal", 1: "Injected anomaly"}))
    fig, axes = plt.subplots(1, 2, figsize=(13, 4.7))
    sns.histplot(view, x="amount_inr", hue="label", log_scale=True, bins=35, stat="density",
                 common_norm=False, element="step", fill=False, ax=axes[0])
    axes[0].set(title="Expense amounts by ground truth", xlabel="Amount (INR, log scale)")
    sns.histplot(view, x="score", hue="label", bins=35, stat="density", common_norm=False,
                 element="step", fill=False, ax=axes[1])
    axes[1].axvline(threshold, color="black", linestyle="--", label="Review threshold")
    axes[1].annotate("Review threshold", (threshold, 0.96), xycoords=("data", "axes fraction"),
                     xytext=(-6, 0), textcoords="offset points", ha="right", va="top")
    axes[1].set(title="Isolation Forest scores by ground truth", xlabel="Anomaly score")
    _save(fig, output, "amount_and_score_distributions")

    fig, axes = plt.subplots(1, 3, figsize=(15.5, 4.6))
    sns.heatmap(forest_metrics["confusion_matrix"], annot=True, fmt="d", cmap="Blues", cbar=False,
                xticklabels=["No review", "Review"], yticklabels=["Normal", "Anomaly"], ax=axes[0])
    axes[0].set(title="Isolation Forest confusion matrix", xlabel="Decision", ylabel="Ground truth")
    for name, values in (("Isolation Forest", scores), ("Amount IQR", baseline)):
        precision, recall, _ = precision_recall_curve(expected, values)
        fpr, tpr, _ = roc_curve(expected, values)
        axes[1].plot(recall, precision, label=name)
        axes[2].plot(fpr, tpr, label=name)
    axes[1].axhline(expected.mean(), color="gray", linestyle=":")
    axes[2].plot([0, 1], [0, 1], color="gray", linestyle=":")
    axes[1].set(title="Precision–recall curve", xlabel="Recall", ylabel="Precision")
    axes[2].set(title="ROC curve", xlabel="False-positive rate", ylabel="True-positive rate")
    axes[1].legend()
    axes[2].legend()
    _save(fig, output, "confusion_and_curves")

    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    anomalies = view.loc[expected.eq(1)]
    anomalies.groupby("department")["flagged"].agg(["size", "sum"]).rename(
        columns={"size": "Ground truth", "sum": "Detected"}
    ).sort_values("Ground truth").plot.barh(ax=axes[0])
    axes[0].set(title="Anomalous expenses by department", xlabel="Expenses", ylabel="")
    detection = pd.DataFrame({
        "Isolation Forest": {k.replace("_", " "): v["detection_rate"] for k, v in forest_metrics["by_anomaly_type"].items()},
        "Amount IQR": {k.replace("_", " "): v["detection_rate"] for k, v in baseline_metrics["by_anomaly_type"].items()},
    })
    detection.plot.barh(ax=axes[1])
    axes[1].set(title="Detection by anomaly type", xlabel="Recall", xlim=(0, 1))
    _save(fig, output, "department_and_type")

    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8))
    monthly = view.assign(month=view["date"].dt.strftime("%Y-%m")).groupby("month")[
        ["is_anomaly", "flagged"]
    ].sum().rename(columns={"is_anomaly": "Ground truth", "flagged": "Reviewed"})
    monthly.plot.bar(ax=axes[0], rot=0)
    axes[0].set(title="Monthly anomalies and review workload", xlabel="", ylabel="Expenses")
    names = ["precision", "recall", "f2", "roc_auc", "average_precision", "precision_at_review_limit"]
    comparison = pd.DataFrame({"Isolation Forest": [forest_metrics[key] for key in names],
                               "Amount IQR": [baseline_metrics[key] for key in names]},
                              index=["Precision", "Recall", "F2", "ROC-AUC", "Average precision", "Precision at review limit"])
    comparison.plot.barh(ax=axes[1])
    axes[1].set(title="Test benchmark comparison", xlabel="Metric", xlim=(0, 1))
    _save(fig, output, "monthly_and_baseline")


def train(*, save_figures=True):
    datasets, metadata = load_verified_datasets()
    partitions = chronological_expenses(datasets["transactions"], metadata)
    ground_truth = datasets["anomalies"].set_index("transaction_id")
    training_history = BehaviorHistory()
    training = transform_expenses(partitions["train"], training_history)
    continued_history = deepcopy(training_history)
    validation = transform_expenses(partitions["validation"], continued_history)
    latency_history = deepcopy(continued_history)
    validation_labels = evaluate_labels(ground_truth, partitions["validation"], validation)

    candidates = []
    for config in CONFIGURATIONS:
        pipeline, seconds = fit_model(training, config)
        values = -pipeline.score_samples(validation)
        threshold = select_threshold(validation_labels, values)
        candidates.append((pipeline, {"parameters": config, "training_seconds": seconds, "threshold": threshold,
                                      "validation": score_metrics(validation_labels, values, threshold)}))
    selected, result = max(candidates, key=lambda item: (item[1]["validation"]["f2"],
                                                         item[1]["validation"]["average_precision"]))
    validation_scores = -selected.score_samples(validation)
    thresholds = risk_thresholds(validation_scores, result["threshold"])
    start = time.perf_counter()
    baseline = fit_baseline(training)
    baseline_seconds = time.perf_counter() - start
    baseline_validation = baseline_scores(validation, baseline)
    baseline_threshold = select_threshold(validation_labels, baseline_validation)

    artifact = {"model_version": MODEL_VERSION, "dataset_version": metadata["dataset_version"],
                "pipeline": selected, "feature_schema": FEATURES, "risk_thresholds": thresholds,
                "parameters": result["parameters"], "baseline_reference": baseline,
                "reference_history": training_history,
                "reference_through": date.fromordinal(training_history.last_day).isoformat(),
                "sklearn_version": version("scikit-learn")}

    # Parameters, preprocessing and thresholds are fixed before transforming or scoring test.
    test = transform_expenses(partitions["test"], continued_history)
    test_labels = evaluate_labels(ground_truth, partitions["test"], test)
    scores = -selected.score_samples(test)
    baseline_test_scores = baseline_scores(test, baseline)
    test_metrics = score_metrics(test_labels, scores, thresholds["High"])
    baseline_metrics = score_metrics(test_labels, baseline_test_scores, baseline_threshold)
    test_rows = partitions["test"].loc[test.index].join(test_labels[["is_anomaly", "anomaly_type"]])
    metrics = {
        "data_context": "Synthetic corporate expenses only", "model_version": MODEL_VERSION,
        "dataset_version": metadata["dataset_version"], "dataset_sha256": metadata["sha256"], "random_state": SEED,
        "dependencies": {"python": platform.python_version(), **{name: version(name) for name in
                         ("numpy", "pandas", "scikit-learn", "scipy", "joblib", "seaborn", "matplotlib")}},
        "selected_parameters": result["parameters"], "training_seconds": result["training_seconds"],
        "splits": {name: {**metadata["splits"]["chronological"][name], "expense_rows": len(rows)}
                   for name, rows in partitions.items()},
        "feature_schema": FEATURES, "history_cutoff": artifact["reference_through"],
        "risk_thresholds": thresholds, "selection_rule": "Maximum validation F2 within 5% review cap; ties use average precision across candidates.",
        "risk_rule": "Medium begins at the validation 90th percentile, capped below High; High is the validation alert threshold; Critical begins at the validation 99.5th percentile, subject to exceeding High.",
        "review_limit_rule": "Top 2% of each scored split, rounded up; stable input order breaks score ties.",
        "validation": result["validation"], "test": test_metrics,
        "configurations": [item for _, item in candidates],
        "baseline": {"name": "Historical department/category log-amount median / IQR",
                     "training_seconds": baseline_seconds, "threshold": baseline_threshold,
                     "validation": score_metrics(validation_labels, baseline_validation, baseline_threshold),
                     "test": baseline_metrics},
        "latency": timed_predictions(artifact, test_rows, latency_history),
        "sample_predictions": sample_predictions(artifact, partitions["train"]),
        "limitations": [
            "Date-only records require strictly prior-day features; same-day duplicates and bursts cannot be recognized from order or timing.",
            "Cumulative activity and new vendor rates shift over time. Validation workload and risk bands may drift.",
            "Anomaly labels were injected. Neither anomaly scores nor risk levels are fraud probabilities.",
        ],
    }
    models = ROOT / "models"
    reports = ROOT / "reports"
    figures = reports / "figures"
    models.mkdir(exist_ok=True)
    reports.mkdir(exist_ok=True)
    joblib.dump(artifact, models / "anomaly_detector.joblib", compress=3)
    (reports / "anomaly_detector_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    if save_figures:
        figures.mkdir(exist_ok=True)
        plot_evaluation(figures, test_rows, scores, baseline_test_scores, thresholds["High"], test_metrics, baseline_metrics)
    return metrics


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-figures", action="store_true", help="Refresh the model and metrics only.")
    result = train(save_figures=not parser.parse_args().skip_figures)
    print(json.dumps({key: result[key] for key in ("selected_parameters", "risk_thresholds", "test", "latency",
                                                  "sample_predictions")}, indent=2))
