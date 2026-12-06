"""Point-in-time expense features and reusable local anomaly inference."""

import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

import pandas as pd

CATEGORICAL = ("department", "category")
NUMERIC = (
    "amount_inr", "log_amount", "day_of_week", "month", "dept_prior_count",
    "dept_prior_log_mean", "dept_log_amount_delta", "dept_category_prior_count",
    "dept_category_log_amount_delta", "dept_count_7d", "dept_count_30d",
    "dept_spend_30d", "dept_category_count_30d", "vendor_prior_count",
    "vendor_count_7d", "vendor_count_30d", "vendor_recency_days", "unseen_vendor",
    "unseen_vendor_in_dept", "rare_vendor_30d", "potential_duplicate_7d", "limited_history",
)
FEATURES = CATEGORICAL + NUMERIC


def parse_expense(record):
    """Validate required fields and normalize missing categorical values."""
    if not hasattr(record, "get") or record.get("transaction_type", "expense") != "expense":
        raise ValueError("An expense record is required.")
    value = record.get("date")
    try:
        if isinstance(value, str):
            day = date.fromisoformat(value)
        elif isinstance(value, datetime):
            day = value.date()
        elif isinstance(value, date):
            day = value
        else:
            raise ValueError
        ordinal = day.toordinal()
        raw_amount = record.get("amount_inr")
        if isinstance(raw_amount, bool):
            raise ValueError
        amount = float(raw_amount)
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError("Provide a valid expense date and a positive finite amount_inr.") from error

    def text(key):
        item = record.get(key)
        return " ".join(item.strip().casefold().split()) if isinstance(item, str) and item.strip() else "(missing)"

    return ordinal, amount, text("department"), text("category"), text("vendor")


@dataclass
class Activity:
    count: int = 0
    log_total: float = 0.0
    days: list = field(default_factory=list)

    def add(self, day, amounts):
        self.count += len(amounts)
        self.log_total += sum(math.log1p(amount) for amount in amounts)
        self.days.append((day, len(amounts), sum(amounts)))

    def rolling(self, day, window):
        count, spend = 0, 0.0
        for previous, daily_count, daily_spend in reversed(self.days):
            if previous < day - window:
                break
            count += daily_count
            spend += daily_spend
        return count, spend

    @property
    def log_mean(self):
        return self.log_total / self.count if self.count else 0.0


@dataclass
class BehaviorHistory:
    """An ordered ledger summary. Insert a complete day only after scoring it."""

    last_day: int = 0
    company: Activity = field(default_factory=Activity)
    departments: dict = field(default_factory=dict)
    dept_categories: dict = field(default_factory=dict)
    vendors: dict = field(default_factory=dict)
    dept_vendors: set = field(default_factory=set)
    signatures: dict = field(default_factory=dict)

    def observe(self, records):
        """Update history with one newly completed day of expense records."""
        self._observe_parsed([parse_expense(record) for record in records])

    def _observe_parsed(self, entries):
        if not entries:
            return
        day = entries[0][0]
        if day <= self.last_day or any(entry[0] != day for entry in entries):
            raise ValueError("Observe one complete day at a time in strictly increasing order.")
        dep_groups, category_groups, vendor_groups = defaultdict(list), defaultdict(list), defaultdict(list)
        for _, amount, department, category, vendor in entries:
            dep_groups[department].append(amount)
            category_groups[department, category].append(amount)
            if vendor != "(missing)":
                vendor_groups[vendor].append(amount)
                self.dept_vendors.add((department, vendor))
                self.signatures[department, category, vendor, round(amount, 2)] = day
        for index, groups in ((self.departments, dep_groups), (self.dept_categories, category_groups),
                              (self.vendors, vendor_groups)):
            for key, amounts in groups.items():
                if key not in index:
                    index[key] = Activity()
                index[key].add(day, amounts)
        self.company.add(day, [entry[1] for entry in entries])
        self.last_day = day

    def features(self, record):
        return self._features_parsed(parse_expense(record))

    def _features_parsed(self, entry):
        day, amount, department, category, vendor = entry
        if day <= self.last_day:
            raise ValueError("Scoring requires a date after the history cutoff.")
        empty = Activity()
        dep = self.departments.get(department, empty)
        combo = self.dept_categories.get((department, category), empty)
        vendor_records = self.vendors.get(vendor, empty)
        vendor_known = vendor != "(missing)"
        log_amount = math.log1p(amount)
        fallback = self.company.log_mean if self.company.count else log_amount
        dep_mean = dep.log_mean if dep.count >= 5 else fallback
        combo_mean = combo.log_mean if combo.count >= 5 else dep_mean
        dept_count, dept_spend = dep.rolling(day, 30)
        vendor_count_30d = vendor_records.rolling(day, 30)[0]
        previous_match = self.signatures.get((department, category, vendor, round(amount, 2)))
        calendar_day = date.fromordinal(day)
        return {
            "department": department, "category": category, "amount_inr": amount,
            "log_amount": log_amount, "day_of_week": calendar_day.weekday(), "month": calendar_day.month,
            "dept_prior_count": dep.count, "dept_prior_log_mean": dep_mean,
            "dept_log_amount_delta": log_amount - dep_mean,
            "dept_category_prior_count": combo.count,
            "dept_category_log_amount_delta": log_amount - combo_mean,
            "dept_count_7d": dep.rolling(day, 7)[0], "dept_count_30d": dept_count,
            "dept_spend_30d": dept_spend, "dept_category_count_30d": combo.rolling(day, 30)[0],
            "vendor_prior_count": vendor_records.count, "vendor_count_7d": vendor_records.rolling(day, 7)[0],
            "vendor_count_30d": vendor_count_30d,
            "vendor_recency_days": min(day - vendor_records.days[-1][0], 366) if vendor_records.count else 366,
            "unseen_vendor": int(vendor_known and not vendor_records.count),
            "unseen_vendor_in_dept": int(vendor_known and (department, vendor) not in self.dept_vendors),
            "rare_vendor_30d": int(vendor_records.count > 0 and vendor_count_30d <= 1),
            "potential_duplicate_7d": int(previous_match is not None and day - previous_match <= 7),
            "limited_history": int(combo.count < 5),
        }


def transform_expenses(expenses, history=None):
    """Generate features in date order, scoring every day against earlier days only."""
    history = history if history is not None else BehaviorHistory()
    output = []
    for _, same_day in expenses.sort_values("date", kind="stable").groupby("date", sort=False):
        entries = [parse_expense(row) for row in same_day.to_dict("records")]
        output.extend((index, history._features_parsed(entry)) for index, entry in zip(same_day.index, entries))
        history._observe_parsed(entries)
    return pd.DataFrame([row for _, row in output], index=[index for index, _ in output], columns=FEATURES)


def predict_anomaly(bundle, transaction, history=None):
    """Score an expense with local inference; indicators describe observed behavior."""
    history = bundle["reference_history"] if history is None else history
    values = history.features(transaction)
    frame = pd.DataFrame([values], columns=bundle["feature_schema"])
    score = float(-bundle["pipeline"].score_samples(frame)[0])
    return describe_anomaly(values, score, bundle["risk_thresholds"])


def describe_anomaly(values, score, thresholds):
    """Build the same review result for individual or batched model scores."""
    flag = score >= thresholds["High"]
    risk = ("Critical" if score >= thresholds["Critical"] else "High" if flag
            else "Medium" if score >= thresholds["Medium"] else "Low")
    indicators = []
    if values["potential_duplicate_7d"]:
        indicators.append("Same vendor, department, category and amount appeared on a prior day within 7 days.")
    if values["unseen_vendor"]:
        indicators.append("Vendor has no earlier recorded expenses.")
    elif values["unseen_vendor_in_dept"]:
        indicators.append("Vendor has no earlier expenses in this department.")
    elif values["rare_vendor_30d"]:
        indicators.append("Vendor has at most one recorded expense in the previous 30 days.")
    if values["limited_history"]:
        indicators.append("Fewer than five earlier expenses for this department and category.")
    ratio = math.exp(values["dept_category_log_amount_delta"])
    if ratio >= 2:
        indicators.append(f"Amount is about {ratio:.1f}x the historical log-scale reference for this expense.")
    elif ratio <= 0.5:
        indicators.append(f"Amount is about {ratio:.2f}x the historical log-scale reference for this expense.")
    action = "No immediate review."
    if risk == "Medium":
        action = "Monitor with routine expense sampling."
    elif flag:
        action = "Verify the source invoice and payment authorization."
        if values["unseen_vendor"]:
            action = "Verify vendor onboarding, the invoice and payment authorization."
    if values["potential_duplicate_7d"]:
        action = "Compare both invoices and payment references before taking action."
    elif values["limited_history"]:
        action = "Verify the invoice and establish a spending history before relying on the score."
    return {"anomaly_score": score, "anomaly_flag": flag, "risk_level": risk,
            "supporting_indicators": indicators, "recommended_review_action": action}
