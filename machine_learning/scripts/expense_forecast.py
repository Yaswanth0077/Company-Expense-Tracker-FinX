"""Point-in-time weekly expense forecasts and budget projections."""

import calendar
import math

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, RegressorMixin

LAGS = (1, 2, 4)
WINDOWS = (4, 8)
MIN_WEEKS = max(*LAGS, *WINDOWS)
HORIZON = 4
NUMERIC = tuple(f"lag_{lag}" for lag in LAGS) + tuple(f"mean_{window}" for window in WINDOWS) + (
    "year_sin", "year_cos", "month_start_days", "late_month_days",
)
FEATURES = ("department", *NUMERIC)


class LastWeekRegressor(RegressorMixin, BaseEstimator):
    """Naive comparator that repeats the last available weekly total."""

    def fit(self, features, target):
        self.n_features_in_ = len(features.columns)
        return self

    def predict(self, features):
        return features["lag_1"].to_numpy()


def monday(day):
    return day - pd.Timedelta(days=day.weekday())


def posted_expenses(transactions):
    dates = pd.to_datetime(transactions["date"], errors="raise").dt.normalize()
    data = transactions.assign(date=dates)
    mask = data["transaction_type"].eq("expense") & data["transaction_status"].eq("posted")
    return data.loc[mask, ["date", "department", "amount_inr"]].copy()


def weekly_panel(expenses, departments, start, end):
    """Aggregate fully observed Monday–Sunday weeks, filling zero-spend weeks."""
    start, end = pd.Timestamp(start).normalize(), pd.Timestamp(end).normalize()
    first = monday(start) + (pd.Timedelta(weeks=1) if start.weekday() else pd.Timedelta(0))
    weeks = pd.date_range(first, end - pd.Timedelta(days=6), freq="W-MON")
    data = expenses.loc[expenses["date"].between(start, end) & expenses["department"].isin(departments)]
    group = data.assign(week=data["date"] - pd.to_timedelta(data["date"].dt.weekday, unit="D"))
    totals = group.groupby(["week", "department"])["amount_inr"].sum().unstack()
    return totals.reindex(index=weeks, columns=list(departments)).fillna(0.0)


def feature_row(week, department, past, lags=LAGS, windows=WINDOWS):
    if len(past) < max(*lags, *windows):
        raise ValueError(f"Need at least {max(*lags, *windows)} complete weeks of observed spending.")
    cycle = 2 * math.pi * (week.dayofyear - 1) / 365.2425
    days = pd.date_range(week, periods=7)
    return {
        "department": department,
        **{f"lag_{lag}": past[-lag] for lag in lags},
        **{f"mean_{window}": float(np.mean(past[-window:])) for window in windows},
        "year_sin": math.sin(cycle), "year_cos": math.cos(cycle),
        "month_start_days": int((days.day <= 7).sum()),
        "late_month_days": int((days.day >= 26).sum()),
    }


def recursive_forecast(bundle, history, first_week, horizon=HORIZON):
    departments = list(history.columns)
    series = {name: history[name].tolist() for name in departments}
    rows = []
    for week in pd.date_range(first_week, periods=horizon, freq="W-MON"):
        features = pd.DataFrame([feature_row(week, name, series[name], bundle["lags"], bundle["windows"])
                                 for name in departments], columns=bundle["feature_schema"])
        predicted = bundle["pipeline"].predict(features)
        for name, value in zip(departments, np.maximum(0, predicted)):
            series[name].append(float(value))
            rows.append({"week_start": week, "department": name, "forecast_inr": float(value)})
    return pd.DataFrame(rows)


def _forecast_as_of(bundle, expenses, as_of, departments, horizon):
    if pd.isna(as_of) or any(name not in bundle["departments"] for name in departments):
        raise ValueError("Use a known department and a valid cutoff date.")
    if as_of < pd.Timestamp(bundle["training_end"]):
        raise ValueError("The cutoff predates model training.")
    observed_start = expenses.loc[expenses["date"].le(as_of), "date"].min()
    if pd.isna(observed_start):
        raise ValueError("No expense history is available through the cutoff.")
    start = max(pd.Timestamp(bundle["history_start"]), observed_start)
    history = weekly_panel(expenses, departments, start, as_of)
    # The first forecast period is the first week that has not fully closed.
    first_week = monday(as_of + pd.Timedelta(days=1))
    return recursive_forecast(bundle, history, first_week, horizon)


def forecast_department_expenses(bundle, transactions, department, as_of):
    """Return the next four full calendar weeks after an inclusive cutoff."""
    cutoff = pd.Timestamp(as_of).normalize()
    if pd.isna(cutoff):
        raise ValueError("A valid cutoff date is required.")
    partial_week = cutoff.weekday() != 6
    forecast = _forecast_as_of(bundle, posted_expenses(transactions), cutoff, (department,),
                               HORIZON + int(partial_week))
    return forecast.iloc[int(partial_week):].reset_index(drop=True)


def project_month_end(bundle, expenses, budgets, as_of, departments):
    """Project the current month using posted actuals and forecast future days only."""
    cutoff = pd.Timestamp(as_of).normalize()
    if pd.isna(cutoff) or cutoff < pd.Timestamp(bundle["training_end"]):
        raise ValueError("Use a valid cutoff on or after the model training end.")
    month_start = cutoff.replace(day=1)
    month_end = cutoff.replace(day=calendar.monthrange(cutoff.year, cutoff.month)[1])
    first_future = cutoff + pd.Timedelta(days=1)
    if first_future <= month_end:
        first_week = monday(first_future)
        horizon = 1 + (monday(month_end) - first_week).days // 7
        forecast = _forecast_as_of(bundle, expenses, cutoff, departments, horizon)
        days = forecast["week_start"].map(lambda week: (
            min(month_end, week + pd.Timedelta(days=6)) - max(first_future, week)
        ).days + 1)
        remaining = (forecast["forecast_inr"] * days / 7).groupby(forecast["department"]).sum()
    else:
        remaining = pd.Series(dtype=float)
    actual = expenses.loc[expenses["date"].between(month_start, cutoff)].groupby("department")["amount_inr"].sum()

    rows = []
    for department in departments:
        if department not in bundle["departments"] or department not in budgets:
            raise ValueError("A known department and allocated budget are required.")
        allocated = float(budgets[department])
        if allocated < 0 or not math.isfinite(allocated):
            raise ValueError("Allocated budget must be finite and nonnegative.")
        actual_to_date = round(float(actual.get(department, 0)), 2)
        forecast_remaining = round(float(remaining.get(department, 0)), 2)
        projected = round(actual_to_date + forecast_remaining, 2)
        overspend = max(0.0, round(projected - allocated, 2))
        utilization = round(100 * projected / allocated, 2) if allocated else None
        watch = allocated > 0 and projected >= 0.80 * allocated
        status, action = "On track", "Continue routine budget monitoring."
        if overspend:
            status, action = "Projected overspend", "Review upcoming commitments and confirm budget adjustments."
        elif watch:
            status, action = "Watch", "Monitor remaining commitments before approving discretionary expenses."
        rows.append({"department": department, "month": cutoff.strftime("%Y-%m"),
                     "actual_to_date_inr": actual_to_date, "forecast_remaining_inr": forecast_remaining,
                     "projected_expenses_inr": projected, "allocated_budget_inr": allocated,
                     "projected_utilization_pct": utilization, "projected_overspend_inr": overspend,
                     "risk_status": status, "recommended_action": action})
    return rows


def predict_budget(bundle, transactions, department, allocated_budget_inr, as_of):
    """Reusable public entry point for a department's point-in-time budget prediction."""
    return project_month_end(bundle, posted_expenses(transactions), {department: allocated_budget_inr},
                             as_of, (department,))[0]
