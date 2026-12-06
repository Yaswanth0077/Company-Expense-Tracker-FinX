"""Tune local expense classifiers, calibrate the winner, and evaluate strict holdouts."""

import json
import platform
import time
from importlib.metadata import version

import joblib
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from sklearn.calibration import CalibratedClassifierCV
from sklearn.dummy import DummyClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.frozen import FrozenEstimator
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score, classification_report, confusion_matrix, f1_score,
    precision_score, recall_score,
)
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.naive_bayes import MultinomialNB
from sklearn.pipeline import Pipeline
from sklearn.svm import LinearSVC

from expense_text import normalize_description, predict_expense
from phase2_data import ROOT, expense_splits, load_verified_datasets

MODEL_VERSION = "2.0.0"
SEED = 42
TARGET_SELECTIVE_ACCURACY = 0.80
MIN_VALIDATION_ACCEPTED = 30
TFIDF_PARAMS = {"ngram_range": (1, 2), "min_df": 2, "sublinear_tf": True,
                "token_pattern": r"(?u)[^\W_]+(?:[./+-][^\W_]+)*"}
CANDIDATES = {
    "Logistic Regression": (LogisticRegression, "C", (0.25, 1.0, 4.0, 16.0),
                            {"max_iter": 1000, "random_state": SEED}),
    "Multinomial Naive Bayes": (MultinomialNB, "alpha", (0.05, 0.25, 1.0, 4.0), {}),
    "Linear SVM": (LinearSVC, "C", (0.05, 0.25, 1.0, 4.0), {"random_state": SEED}),
}
SAMPLES = (
    "Monthly AWS EC2 hosting charges.",
    "Annual Adobe Creative Cloud renewal.",
    "Employee flight tickets for a client meeting.",
    "Office electricity bill for November.",
    "Purchase of five developer laptops.",
    "Digital advertising campaign payment.",
)


def scores(expected, predicted, labels, weights=None):
    args = {"labels": labels, "sample_weight": weights, "zero_division": 0}
    return {
        "accuracy": float(accuracy_score(expected, predicted, sample_weight=weights)),
        "macro_precision": float(precision_score(expected, predicted, average="macro", **args)),
        "macro_recall": float(recall_score(expected, predicted, average="macro", **args)),
        "macro_f1": float(f1_score(expected, predicted, average="macro", **args)),
        "weighted_f1": float(f1_score(expected, predicted, average="weighted", **args)),
    }


def make_pipeline(estimator):
    return Pipeline([
        ("tfidf", TfidfVectorizer(preprocessor=normalize_description, **TFIDF_PARAMS)),
        ("classifier", estimator),
    ])


def tune(fit, validation, labels):
    results, finalists = [], []
    for name, (estimator_type, parameter, options, fixed) in CANDIDATES.items():
        trials = []
        for option in options:
            pipeline = make_pipeline(estimator_type(**fixed, **{parameter: option}))
            start = time.perf_counter()
            pipeline.fit(fit["description"], fit["category"])
            duration = time.perf_counter() - start
            metrics = scores(validation["category"], pipeline.predict(validation["description"]), labels)
            trials.append(({"parameters": {parameter: option, **fixed}, "training_seconds": duration,
                            "validation": metrics}, pipeline))
        winner, pipeline = max(trials, key=lambda item: item[0]["validation"]["macro_f1"])
        winner["validation_inference_latency"] = latency(
            lambda value: pipeline.predict([value]), validation["description"]
        )
        results.append({"model": name, **winner, "trials": [trial for trial, _ in trials]})
        finalists.append(pipeline)
    selected = max(range(len(results)), key=lambda index: results[index]["validation"]["macro_f1"])
    return results, selected, finalists[selected]


def classification_output(bundle, frame):
    descriptions = frame["description"]
    calibrated = bundle["calibrated"]
    probabilities = calibrated.predict_proba(descriptions)
    predicted = calibrated.classes_[probabilities.argmax(axis=1)]
    confidence = probabilities.max(axis=1)
    tfidf = bundle["pipeline"].named_steps["tfidf"]
    supported = tfidf.transform(descriptions).getnnz(axis=1) > 0
    correct = predicted == frame["category"].to_numpy()
    return predicted, confidence, supported, correct, probabilities


def selective_result(confidence, supported, correct, threshold):
    mask = supported & (confidence >= threshold) if threshold is not None else np.zeros(len(correct), dtype=bool)
    return {"accepted": int(mask.sum()), "manual_review": int((~mask).sum()),
            "coverage": float(mask.mean()), "accuracy_among_accepted": float(correct[mask].mean()) if mask.any() else None}


def validation_threshold(confidence, supported, correct):
    for threshold in np.unique(confidence[supported]):
        result = selective_result(confidence, supported, correct, threshold)
        if (result["accepted"] >= MIN_VALIDATION_ACCEPTED
                and result["accuracy_among_accepted"] >= TARGET_SELECTIVE_ACCURACY):
            return float(threshold), result
    return None, selective_result(confidence, supported, correct, None)


def reliability(probabilities, confidence, correct, targets, labels):
    # Top-label ECE over ten equal-width bins and multiclass Brier score.
    bins = np.minimum((10 * confidence).astype(int), 9)
    ece = sum(mask.mean() * abs(confidence[mask].mean() - correct[mask].mean())
              for index in range(10) if (mask := bins == index).any())
    encoded = np.asarray(targets)[:, None] == np.asarray(labels)[None, :]
    return {"top_label_ece_10_bins": float(ece),
            "multiclass_brier_score": float(np.mean(np.sum((probabilities - encoded) ** 2, axis=1)))}


def latency(predict, descriptions):
    samples = descriptions.sample(n=min(100, len(descriptions)), random_state=SEED).tolist()
    predict(samples[0])
    timings = []
    for description in samples:
        start = time.perf_counter_ns()
        predict(description)
        timings.append((time.perf_counter_ns() - start) / 1_000_000)
    return {"median_ms": float(np.median(timings)), "p95_ms": float(np.percentile(timings, 95)),
            "single_row_requests": len(timings)}


def figures(metrics, folder):
    sns.set_theme(style="whitegrid")
    fig, ax = plt.subplots(figsize=(8, 4))
    comparison = metrics["comparison"]
    names = [row["model"] for row in comparison]
    values = [row["validation"]["macro_f1"] for row in comparison]
    bars = ax.barh(names, values, color=["#287980" if name == metrics["selected_model"] else "#849cb4"
                                        for name in names])
    ax.bar_label(bars, fmt="%.3f", padding=3)
    ax.set(xlabel="Macro F1", title="Expense classification on strict validation holdout",
           xlim=(0, min(1.1, max(values) + 0.12)))
    fig.tight_layout()
    fig.savefig(folder / "classifier_validation_comparison.png", dpi=150)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(12, 9))
    labels = metrics["labels"]
    sns.heatmap(metrics["test"]["confusion_matrix"], fmt="d", annot=True, cmap="Blues",
                xticklabels=labels, yticklabels=labels, ax=ax)
    ax.set(xlabel="Predicted category", ylabel="Actual category",
           title="Selected classifier on strict test holdout (before abstention)")
    ax.tick_params(axis="x", labelrotation=48)
    for label in ax.get_xticklabels():
        label.set_ha("right")
    fig.tight_layout()
    fig.savefig(folder / "classifier_test_confusion_matrix.png", dpi=150)
    plt.close(fig)


def train():
    frames, metadata = load_verified_datasets()
    splits, split_audit = expense_splits(frames["transactions"], metadata)
    training, validation = splits["train"], splits["validation"]
    labels = sorted(training["category"].unique().tolist())
    # Calibration samples use disjoint normalized descriptions from the training window.
    fold = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    fit_index, calibration_index = next(fold.split(training, training["category"], training["normalized"]))
    fit, calibration = training.iloc[fit_index], training.iloc[calibration_index]
    if set(fit["category"]) != set(labels) or set(calibration["category"]) != set(labels):
        raise ValueError("Calibration and model fitting each require all expense classes.")

    results, selected, pipeline = tune(fit, validation, labels)
    baseline = DummyClassifier(strategy="most_frequent")
    start = time.perf_counter()
    baseline.fit(np.zeros((len(fit), 1)), fit["category"])
    baseline_seconds = time.perf_counter() - start
    baseline_validation = baseline.predict(np.zeros((len(validation), 1)))

    start = time.perf_counter()
    calibrated = CalibratedClassifierCV(FrozenEstimator(pipeline), method="sigmoid")
    calibrated.fit(calibration["description"], calibration["category"])
    calibration_seconds = time.perf_counter() - start
    bundle = {"model_version": MODEL_VERSION, "dataset_version": metadata["dataset_version"],
              "pipeline": pipeline, "calibrated": calibrated, "confidence_threshold": None,
              "sklearn_version": version("scikit-learn")}
    val_pred, val_conf, val_support, val_correct, val_proba = classification_output(bundle, validation)
    threshold, selective_validation = validation_threshold(val_conf, val_support, val_correct)
    bundle["confidence_threshold"] = threshold

    # Model, preprocessing and threshold are frozen before scoring this partition.
    test = splits["test"]
    predicted, confidence, supported, correct, probabilities = classification_output(bundle, test)
    test_baseline = baseline.predict(np.zeros((len(test), 1)))
    repeat_weights = 1 / test.groupby("normalized")["normalized"].transform("size")
    test_per_class = classification_report(test["category"], predicted, labels=labels,
                                           output_dict=True, zero_division=0)
    metrics = {
        "model_version": MODEL_VERSION, "dataset_version": metadata["dataset_version"],
        "dataset_sha256": metadata["sha256"], "seed": SEED,
        "dependencies": {"python": platform.python_version(), **{
            name: version(name) for name in ("numpy", "pandas", "matplotlib", "seaborn", "scikit-learn",
                                            "joblib", "nbclient", "nbformat", "ipykernel", "scipy")
        }},
        "selected_model": results[selected]["model"], "selected_parameters": results[selected]["parameters"],
        "tfidf_parameters": TFIDF_PARAMS,
        "splits": {"strict_partitions": split_audit, "chronological": metadata["splits"]["chronological"],
                   "partition_rule": "Intersection of chronological window and its assigned vendor/description family.",
                   "fit_rows": len(fit), "calibration_rows": len(calibration),
                   "fit_unique_descriptions": int(fit["normalized"].nunique()),
                   "calibration_unique_descriptions": int(calibration["normalized"].nunique())},
        "labels": labels,
        "comparison": [{"model": "Majority baseline",
                        "training_seconds": baseline_seconds,
                        "validation_inference_latency": latency(
                            lambda _: baseline.predict([[0]]), validation["description"]
                        ),
                        "validation": scores(validation["category"], baseline_validation, labels)}, *results],
        "calibration": {"method": "sigmoid on grouped training holdout", "seconds": calibration_seconds,
                        "validation": reliability(val_proba, val_conf, val_correct, validation["category"], labels),
                        "test": reliability(probabilities, confidence, correct, test["category"], labels)},
        "confidence_rule": {"threshold": threshold, "validation_accuracy_target": TARGET_SELECTIVE_ACCURACY,
                            "min_validation_accepted": MIN_VALIDATION_ACCEPTED,
                            "validation": selective_validation,
                            "test": selective_result(confidence, supported, correct, threshold)},
        "selected_calibrated_validation": scores(validation["category"], val_pred, labels),
        "test": {**scores(test["category"], predicted, labels),
                 "majority_baseline": scores(test["category"], test_baseline, labels),
                 "equal_weight_per_normalized_description": scores(test["category"], predicted, labels, repeat_weights),
                 "out_of_vocabulary_rows": int((~supported).sum()),
                 "per_class": {label: test_per_class[label] for label in labels},
                 "confusion_matrix": confusion_matrix(test["category"], predicted, labels=labels).tolist(),
                 "inference_latency": latency(lambda value: predict_expense(bundle, value), test["description"])},
        "sample_predictions": [{"description": value, **predict_expense(bundle, value)} for value in SAMPLES],
    }

    models, reports = ROOT / "models", ROOT / "reports"
    figures_folder = reports / "figures"
    models.mkdir(exist_ok=True)
    figures_folder.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, models / "expense_classifier.joblib", compress=3)
    (reports / "expense_classifier_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    figures(metrics, figures_folder)
    return metrics


if __name__ == "__main__":
    results = train()
    print(json.dumps({key: results[key] for key in ("selected_model", "selected_parameters", "confidence_rule",
                                                     "test", "sample_predictions")}, indent=2))
