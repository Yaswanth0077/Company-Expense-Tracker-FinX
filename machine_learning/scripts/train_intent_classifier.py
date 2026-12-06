"""Train and evaluate the FinX Analyst intent classifier without external inference."""

import json
import platform
from importlib.metadata import version

import joblib
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, f1_score, recall_score
from sklearn.pipeline import FeatureUnion, Pipeline

from intent_text import normalize_question
from phase2_data import ROOT, SPLITS, load_verified_datasets

MODEL_VERSION = "5.0.0"
SEED = 42
TARGET_ACCURACY = 0.65
MIN_ACCEPTED = 30


def split_intents(dataset):
    frame = dataset.assign(normalized=dataset["question"].map(normalize_question))
    if (set(frame["split"]) != set(SPLITS) or frame["normalized"].eq("").any()
            or frame.groupby("paraphrase_family")["split"].nunique().max() != 1
            or frame.groupby("normalized")["split"].nunique().max() != 1):
        raise ValueError("Paraphrase families and normalized texts must be disjoint across partitions.")
    return {split: frame.loc[frame["split"].eq(split)] for split in SPLITS}


def evaluate(pipeline, frame, threshold=None, choose_threshold=False):
    probabilities = pipeline.predict_proba(frame["normalized"])
    predicted = pipeline.classes_[probabilities.argmax(axis=1)]
    confidence = probabilities.max(axis=1)
    supported = pipeline.named_steps["tfidf"].transform(frame["normalized"]).getnnz(axis=1) > 0
    labels = pipeline.classes_
    expected = frame["intent"].to_numpy()
    correct = predicted == expected
    if choose_threshold:
        for candidate in np.unique(confidence[supported]):
            subset = supported & (confidence >= candidate)
            if subset.sum() >= MIN_ACCEPTED and correct[subset].mean() >= TARGET_ACCURACY:
                threshold = float(candidate)
                break
    accepted = supported & (confidence >= threshold) if threshold is not None else np.zeros(len(frame), dtype=bool)
    return {
        "accuracy": accuracy_score(expected, predicted),
        "macro_f1": f1_score(expected, predicted, labels=labels, average="macro", zero_division=0),
        "per_class_recall": dict(zip(labels, recall_score(expected, predicted, labels=labels,
                                                        average=None, zero_division=0).tolist())),
        "fallback": {"accepted": int(accepted.sum()), "abstained": int((~accepted).sum()),
                     "coverage": float(accepted.mean()),
                     "accuracy_when_accepted": float(correct[accepted].mean()) if accepted.any() else None},
    }, threshold


def train():
    datasets, metadata = load_verified_datasets()
    partitions = split_intents(datasets["intents"])
    pipeline = Pipeline([
        ("tfidf", FeatureUnion([
            ("words", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
            ("characters", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True)),
        ])),
        ("classifier", LogisticRegression(C=4.0, max_iter=1000, random_state=SEED)),
    ])
    pipeline.fit(partitions["train"]["normalized"], partitions["train"]["intent"])
    validation, threshold = evaluate(pipeline, partitions["validation"], choose_threshold=True)
    test, _ = evaluate(pipeline, partitions["test"], threshold)
    bundle = {"model_version": MODEL_VERSION, "dataset_version": metadata["dataset_version"],
              "pipeline": pipeline, "confidence_threshold": threshold, "sklearn_version": version("scikit-learn")}
    results = {
        "model_version": MODEL_VERSION, "dataset_version": metadata["dataset_version"], "seed": SEED,
        "dataset_sha256": metadata["sha256"]["financial_intents.csv"],
        "data_context": "Synthetic paraphrase-family holdout",
        "model": "Word and character TF-IDF with Logistic Regression",
        "parameters": {"word_ngrams": [1, 2], "character_ngrams": [3, 5], "C": 4.0, "max_iter": 1000},
        "versions": {"python": platform.python_version(), **{name: version(name) for name in
                     ("numpy", "pandas", "scikit-learn", "scipy", "joblib")}},
        "splits": {key: {"rows": len(frame), "families": frame["paraphrase_family"].nunique()}
                   for key, frame in partitions.items()},
        "confidence_threshold": threshold, "threshold_target_accuracy": TARGET_ACCURACY,
        "minimum_validation_acceptances": MIN_ACCEPTED, "validation": validation, "test": test,
        "limitations": ["Each intent validation/test split has only one synthetic family.",
                        "Probabilities rank intent confidence and do not establish reliability on real questions."],
    }
    models, reports = ROOT / "models", ROOT / "reports"
    models.mkdir(exist_ok=True)
    reports.mkdir(exist_ok=True)
    joblib.dump(bundle, models / "intent_classifier.joblib", compress=3)
    (reports / "intent_classifier_metrics.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return results


if __name__ == "__main__":
    metrics = train()
    print(json.dumps({key: metrics[key] for key in ("confidence_threshold", "validation", "test")}, indent=2))
