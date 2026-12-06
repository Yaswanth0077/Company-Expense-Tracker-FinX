"""Fit and evaluate FinX weekly expense forecasts and midmonth budget alerts."""

import json
import platform
from importlib.metadata import version

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import (
    confusion_matrix, f1_score, mean_absolute_error, precision_score, r2_score,
    recall_score, root_mean_squared_error,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

from expense_forecast import (
    FEATURES, HORIZON, LAGS, MIN_WEEKS, NUMERIC, WINDOWS, LastWeekRegressor, feature_row, posted_expenses,
    project_month_end, recursive_forecast, weekly_panel,
)
from phase2_data import ROOT, load_verified_datasets

MODEL_VERSION = "4.0.0"
NAIVE = "Last completed week"


def supervised(panel):
    features, targets = [], []
    for index in range(MIN_WEEKS, len(panel)):
        week = panel.index[index]
        for name in panel.columns:
            features.append(feature_row(week, name, panel[name].iloc[:index].tolist()))
            targets.append(panel[name].iloc[index])
    return pd.DataFrame(features, columns=FEATURES), targets


def fit_candidate(estimator, train, target):
    preprocessing = ColumnTransformer([
        ("department", OneHotEncoder(handle_unknown="ignore", sparse_output=False), ["department"]),
        ("numbers", "passthrough", list(NUMERIC)),
    ])
    return Pipeline([("features", preprocessing), ("model", estimator)]).fit(train, target)


def rolling_backtest(bundle, panel, period):
    """Fixed fitted model; each weekly origin reveals actuals only up to the preceding Sunday."""
    start, end = pd.Timestamp(period["start"]), pd.Timestamp(period["end"])
    dates = panel.index[(panel.index >= start) & (panel.index + pd.Timedelta(days=HORIZON * 7 - 1) <= end)]
    rows = []
    for origin in dates:
        history = panel.loc[panel.index < origin]
        predicted = recursive_forecast(bundle, history, origin, HORIZON)
        predicted["actual_inr"] = [
            float(panel.at[week, department])
            for week, department in zip(predicted["week_start"], predicted["department"])
        ]
        predicted["origin"] = origin
        predicted["horizon_weeks"] = ((predicted["week_start"] - origin).dt.days // 7) + 1
        rows.append(predicted)
    if not rows:
        raise ValueError("Evaluation period needs at least four complete target weeks.")
    return pd.concat(rows, ignore_index=True)


def regression_metrics(rows):
    actual, predicted = rows["actual_inr"], rows["forecast_inr"]
    return {"mae_inr": float(mean_absolute_error(actual, predicted)),
            "rmse_inr": float(root_mean_squared_error(actual, predicted)),
            "r2": float(r2_score(actual, predicted)), "predictions": len(rows),
            "origins": int(rows["origin"].nunique())}


def alert_metrics(expected, predicted):
    matrix = confusion_matrix(expected, predicted, labels=[False, True])
    tn, fp, fn, tp = (int(value) for value in matrix.ravel())
    return {"precision": precision_score(expected, predicted, zero_division=0),
            "recall": recall_score(expected, predicted, zero_division=0),
            "f1": f1_score(expected, predicted, zero_division=0),
            "confusion_matrix": matrix.tolist(), "false_positives": fp, "false_negatives": fn,
            "true_positives": tp, "true_negatives": tn, "alerts": tp + fp}


def budget_backtest(bundle, expenses, budgets, bounds):
    rows = []
    first, last = pd.Timestamp(bounds["start"]), pd.Timestamp(bounds["end"])
    for month, group in budgets.groupby("month"):
        start = pd.Timestamp(f"{month}-01")
        end = start + pd.offsets.MonthEnd(0)
        if start < first or end > last:
            continue
        cutoff = start.replace(day=15)
        allocations = group.set_index("department")["allocated_budget_inr"].to_dict()
        realized = group.set_index("department")["overspending_status"].eq("over_budget").to_dict()
        for projected in project_month_end(bundle, expenses, allocations, cutoff, bundle["departments"]):
            name = projected["department"]
            actual = projected["actual_to_date_inr"]
            allocated = allocations[name]
            rows.append({**projected, "as_of": cutoff.date().isoformat(),
                         "actually_over_budget": bool(realized[name]),
                         "predictive_alert": projected["projected_overspend_inr"] > 0,
                         "existing_80_percent_warning": bool(actual > allocated or (
                             allocated > 0 and actual >= 0.80 * allocated
                         ))})
    if not rows:
        raise ValueError("Budget evaluation needs a complete month.")
    frame = pd.DataFrame(rows)
    actual = frame["actually_over_budget"]
    return {"department_months": len(rows), "overspending_outcomes": int(actual.sum()),
            "predictive": alert_metrics(actual, frame["predictive_alert"]),
            "warning_80_percent": alert_metrics(actual, frame["existing_80_percent_warning"]),
            "cases": rows}


def train():
    datasets, metadata = load_verified_datasets()
    expenses = posted_expenses(datasets["transactions"])
    departments = tuple(sorted(datasets["budgets"]["department"].unique()))
    periods = metadata["splits"]["chronological"]
    start, train_end = periods["train"]["start"], periods["train"]["end"]
    train_panel = weekly_panel(expenses, departments, start, train_end)
    x, y = supervised(train_panel)
    candidates = {NAIVE: LastWeekRegressor(), "Linear Regression": LinearRegression(),
                  "Random Forest": RandomForestRegressor(n_estimators=120, min_samples_leaf=4,
                                                        max_features=0.85, random_state=42, n_jobs=1)}
    common = {"model_version": MODEL_VERSION, "dataset_version": metadata["dataset_version"],
              "history_start": start, "training_end": train_end, "departments": departments,
              "lags": LAGS, "windows": WINDOWS, "feature_schema": FEATURES, "horizon_weeks": HORIZON,
              "sklearn_version": version("scikit-learn"),
              "aggregation": "posted expense INR per department, Monday–Sunday"}
    bundles, validation = {}, {}
    validation_panel = weekly_panel(expenses, departments, start, periods["validation"]["end"])
    for name, estimator in candidates.items():
        pipeline = (Pipeline([("model", estimator)]).fit(x, y) if name == NAIVE
                    else fit_candidate(estimator, x, y))
        bundles[name] = {**common, "model_name": name, "pipeline": pipeline}
        validation[name] = regression_metrics(rolling_backtest(bundles[name], validation_panel, periods["validation"]))
    # The fallback can win. This prevents shipping a weaker estimator than the naive baseline.
    selected = min(validation, key=lambda name: validation[name]["mae_inr"])
    bundle = bundles[selected]

    test_panel = weekly_panel(expenses, departments, start, periods["test"]["end"])
    held_out = rolling_backtest(bundle, test_panel, periods["test"])
    test_naive = rolling_backtest(bundles[NAIVE], test_panel, periods["test"])
    forecast = recursive_forecast(bundle, test_panel, test_panel.index[-1] + pd.Timedelta(weeks=1))
    final_week_end = test_panel.index[-1] + pd.Timedelta(days=6)
    samples = forecast.loc[forecast["department"].eq("Engineering")].copy()
    samples["week_start"] = samples["week_start"].dt.strftime("%Y-%m-%d")
    results = {
        "data_context": "Synthetic corporate expenses only", "selected_model": selected,
        "model_version": MODEL_VERSION, "dataset_version": metadata["dataset_version"],
        "dataset_sha256": metadata["sha256"], "random_state": 42,
        "dependencies": {"python": platform.python_version(), **{name: version(name) for name in
                         ("pandas", "numpy", "scikit-learn", "scipy", "joblib")}},
        "feature_configuration": {key: common[key] for key in
                                  ("history_start", "training_end", "aggregation", "feature_schema", "lags", "windows")},
        "splits": periods, "training_examples": len(x),
        "rolling_evaluation": "Weekly Monday origins, recursive horizons 1–4; all target weeks fall wholly in the split.",
        "selection_metric": "Minimum validation MAE (INR) across all four horizons and departments.",
        "validation": validation, "test": regression_metrics(held_out),
        "test_naive_baseline": regression_metrics(test_naive),
        "test_by_horizon": {str(horizon): regression_metrics(group)
                            for horizon, group in held_out.groupby("horizon_weeks")},
        "budget_evaluation": {
            "rule": "As of day 15 inclusive. Alert only if projected month-end spending exceeds the allocation. Existing rule warns at 80% spent.",
            "validation": budget_backtest(bundle, expenses, datasets["budgets"], periods["validation"]),
            "test": budget_backtest(bundle, expenses, datasets["budgets"], periods["test"]),
        },
        "example_four_week_forecast": {"as_of": final_week_end.date().isoformat(),
                                       "rows": samples.to_dict("records")},
        "limitations": [
            "One synthetic company, only two annual cycles, and budgets are part of the generator's spending assumptions.",
            "Posted status is assumed known on the transaction date because the dataset lacks posting timestamps.",
            "Forecast amounts within each week are spread uniformly across days for month-end projection.",
            "Four-step forecasts feed predictions back as lags. Rolling errors overlap and do not represent independent samples.",
        ],
    }
    models, reports = ROOT / "models", ROOT / "reports"
    models.mkdir(exist_ok=True)
    reports.mkdir(exist_ok=True)
    joblib.dump(bundle, models / "expense_forecaster.joblib", compress=3)
    (reports / "expense_forecaster_metrics.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    return results


if __name__ == "__main__":
    result = train()
    print(json.dumps({key: result[key] for key in ("selected_model", "validation", "test", "test_naive_baseline")},
                     indent=2))
    print(json.dumps({key: value for key, value in result["budget_evaluation"]["test"].items() if key != "cases"},
                     indent=2))
