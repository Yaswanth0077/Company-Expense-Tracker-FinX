"""Read-only FinX Analyst over an explicitly authorized, single-source ledger."""

import re
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP

import numpy as np
import pandas as pd

from analyst_entities import COMMANDS, command_prefix, extract_entities, month_period
from anomaly_features import transform_expenses
from expense_forecast import forecast_department_expenses, posted_expenses, predict_budget
from intent_text import predict_intent, question_core

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
MUTATION = re.compile(r"\b(?:delete|remove|add|create|update|edit|transfer|send|reset|change|approve)\s+"
                      r"(?:all |the |a |my |our |your )?(?:transactions?|budgets?|payments?|records?|"
                      r"invoices?|money|salary|passwords?|wi-fi)\b")
GROUP_REQUIRED = {"department_spending", "budget_status", "overspending_risk", "expense_forecasting"}
BUDGET_INTENTS = {"budget_status", "overspending_risk"}


def money(value):
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise ValueError("Invalid financial amount.")
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def format_inr(value):
    return f"INR {money(value):,.2f}"


@dataclass(frozen=True)
class AuthorizedLedger:
    """Caller asserts authorized scope and complete coverage. No data access occurs here.

    Frames use the synthetic ledger schema, including transaction status, recorded date,
    INR amount, department, category and type. Budget rows carry month, department and
    optional category plus the allocation known at the relevant decision date.
    """

    records: pd.DataFrame
    budgets: pd.DataFrame
    source: str
    coverage_start: str
    as_of: str
    departments: tuple

    def __post_init__(self):
        if self.source not in {"demo", "real"} or not self.departments:
            raise ValueError("Declare a single data source and the authorized departments.")
        start, cutoff = pd.Timestamp(self.coverage_start).normalize(), pd.Timestamp(self.as_of).normalize()
        if pd.isna(start) or pd.isna(cutoff) or start > cutoff:
            raise ValueError("Provide valid ledger coverage dates.")
        required = {"date", "department", "category", "amount_inr", "transaction_type", "transaction_status"}
        if missing := required.difference(self.records.columns):
            raise ValueError(f"Missing transaction fields: {', '.join(sorted(missing))}")
        records = self.records.copy(deep=True)
        records["date"] = pd.to_datetime(records["date"], errors="raise").dt.normalize()
        if (records["date"].isna().any() or not records["department"].isin(self.departments).all()
                or not records["transaction_type"].isin(("income", "expense")).all()
                or not records["transaction_status"].isin(("posted", "pending", "voided")).all()):
            raise ValueError("Records must match the declared authorized department scope and ledger schema.")
        records = records.loc[records["date"].between(start, cutoff)].copy()
        records["amount_inr"] = records["amount_inr"].map(money)
        if records["amount_inr"].le(ZERO).any():
            raise ValueError("Transaction amounts must be positive.")
        budgets = self.budgets.copy(deep=True)
        if not budgets.empty:
            if not {"month", "department", "allocated_budget_inr"}.issubset(budgets.columns):
                raise ValueError("Budget rows need month, department and allocated amount.")
            if not budgets["department"].isin(self.departments).all():
                raise ValueError("Budget rows must match the authorized departments.")
            budgets["allocated_budget_inr"] = budgets["allocated_budget_inr"].map(money)
            budget_keys = ["month", "department", *(["category"] if "category" in budgets else [])]
            if budgets.duplicated(budget_keys).any() or budgets["allocated_budget_inr"].lt(ZERO).any():
                raise ValueError("Budget keys must be unique and allocations nonnegative.")
        object.__setattr__(self, "records", records)
        object.__setattr__(self, "budgets", budgets)
        object.__setattr__(self, "coverage_start", start)
        object.__setattr__(self, "as_of", cutoff)


class QueryUnavailable(ValueError):
    """The authorized ledger does not support this requested calculation."""


class FinXAnalyst:
    def __init__(self, intent_bundle, *, forecaster=None, anomaly_detector=None):
        self.intent_bundle = intent_bundle
        self.forecaster = forecaster
        self.anomaly_detector = anomaly_detector

    @staticmethod
    def _result(ledger, status, text, intent=None, confidence=None):
        label = "Synthetic demo" if ledger.source == "demo" else "Authorized ledger"
        return {"status": status, "intent": intent, "confidence": confidence,
                "source": ledger.source, "response": f"{label}: {text}"}

    def answer(self, question, ledger, *, confirmed_intent=None):
        """Answer a question, optionally after the caller confirms the intended operation."""
        core = question_core(question)
        text = core.strip(" .?!")
        if not text or core.count("?") > 1:
            return self._result(ledger, "clarify", "Ask one financial question at a time.")
        if MUTATION.search(text) or re.search(r"\b(?:weather|cricket scores?|write (?:a )?poem|cook for dinner)\b", text):
            return self._result(ledger, "unsupported", "I can answer read-only financial questions from the supplied records.")
        canonical, length = command_prefix(text)
        categories = tuple(ledger.records["category"].dropna().astype(str).unique())
        try:
            departments, categories, periods, rolling, remainder = extract_entities(
                text[length:] if canonical else text, ledger.as_of, ledger.departments, categories
            )
        except (TypeError, ValueError, OverflowError):
            return self._result(ledger, "clarify", "Use a valid date such as 2026-11 or 2026-11-15.")
        if canonical and re.sub(r"\b(?:for|in|on|of|the|and|to|vs|versus|with)\b|[\s,/:]+", "", remainder):
            return self._result(ledger, "clarify", "Specify a recognized department, category, or date such as 2026-11.")
        if not canonical and re.search(
            r"\b(?:this year|last year|next year|next quarter|last quarter)\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b",
            remainder,
        ):
            return self._result(ledger, "clarify", "Specify a month, quarter to date, or an ISO date.")
        if not canonical and re.search(r"\b(?:for|in)\s+(?!(?:total|all|each)\b)[a-z]+", " ".join(remainder.split())):
            return self._result(ledger, "clarify", "Specify a recognized department, category, or date.")
        confidence = None
        if confirmed_intent is not None:
            if confirmed_intent not in COMMANDS.values() or (canonical and canonical != confirmed_intent):
                return self._result(ledger, "clarify", "Confirm one supported financial operation.")
            intent = confirmed_intent
        elif canonical:
            intent = canonical
        else:
            routed = predict_intent(self.intent_bundle, question)
            intent, confidence = routed["intent"], routed["confidence"]
            if routed["status"] == "unsupported":
                return self._result(ledger, "unsupported", "I can answer read-only financial questions.", intent, confidence)
            if routed["status"] != "ok":
                return self._result(ledger, "clarify",
                                    "I’m unsure which calculation you want. Try “revenue in 2026-11”, "
                                    "“budget status for Engineering”, or another explicit financial command.",
                                    confidence=confidence)
        if len(departments) > 1 or len(categories) > 1 or len(periods) > (2 if intent == "monthly_comparison" else 1):
            return self._result(ledger, "clarify", "Select one department and category, and specify the period to use.", intent, confidence)
        department = next(iter(departments), None)
        category = next(iter(categories), None)
        period = next(iter(periods), month_period(ledger.as_of))
        if department and department not in ledger.departments:
            return self._result(ledger, "unavailable", "The supplied records do not cover that department.", intent, confidence)
        if intent in GROUP_REQUIRED and not department:
            return self._result(ledger, "clarify", "Which authorized department should I use?", intent, confidence)
        if rolling and intent != "expense_forecasting":
            return self._result(ledger, "clarify", "Choose a historical period or ask for an expense forecast.", intent, confidence)
        if category and intent in {"total_revenue", "operating_surplus", "expense_forecasting", "overspending_risk"}:
            return self._result(ledger, "clarify", "This calculation uses department-wide records. Omit the category filter.", intent, confidence)
        try:
            response = self._query(ledger, intent, department, category, period, periods)
        except QueryUnavailable as error:
            return self._result(ledger, "unavailable", str(error), intent, confidence)
        return self._result(ledger, "ok", response, intent, confidence)

    @staticmethod
    def _filter(ledger, period, department, category, *, complete=False):
        if period.start < ledger.coverage_start or period.start > ledger.as_of or (complete and period.end > ledger.as_of):
            raise QueryUnavailable("The requested period falls outside the supplied ledger coverage.")
        end = min(period.end, ledger.as_of)
        records = ledger.records
        rows = records.loc[records["date"].between(period.start, end) & records["transaction_status"].eq("posted")]
        if department:
            rows = rows.loc[rows["department"].eq(department)]
        if category:
            rows = rows.loc[rows["category"].eq(category)]
        return rows, end

    @staticmethod
    def _budget(ledger, department, category, period):
        if not ledger.budgets.empty and period.kind == "month":
            rows = ledger.budgets
            rows = rows.loc[rows["department"].eq(department) & rows["month"].eq(period.start.strftime("%Y-%m"))]
            if "category" in rows:
                rows = rows.loc[rows["category"].eq(category) if category else rows["category"].isna()]
            elif category:
                rows = rows.iloc[:0]
            if len(rows) == 1:
                return rows.iloc[0]["allocated_budget_inr"]
        raise QueryUnavailable("No matching authorized monthly budget was supplied.")

    def _query(self, ledger, intent, department, category, period, periods):
        scope = department or "the authorized departments"
        if intent == "expense_forecasting":
            if periods and (period.kind != "month" or period.start != ledger.as_of.replace(day=1)):
                raise QueryUnavailable("The forecast covers the next four full weeks from the ledger cutoff. Use “expense forecast” without a month.")
            if self.forecaster is None:
                raise QueryUnavailable("No local expense forecaster was supplied.")
            try:
                forecast = forecast_department_expenses(self.forecaster, self._forecast_records(ledger, department),
                                                        department, ledger.as_of)
            except ValueError as error:
                raise QueryUnavailable("The supplied department history is insufficient for a four-week forecast.") from error
            rows = "; ".join(f"week of {row.week_start.date()}: {format_inr(row.forecast_inr)}"
                             for row in forecast.itertuples(index=False))
            return f"Projected expenses for {scope}: {rows}."

        rows, end = self._filter(ledger, period, department, category)
        expenses = rows.loc[rows["transaction_type"].eq("expense")]
        spending = expenses["amount_inr"].sum() if len(expenses) else ZERO
        income = rows.loc[rows["transaction_type"].eq("income"), "amount_inr"].sum() if len(rows) else ZERO
        label = period.label + (f" through {end.date()}" if end < period.end else "")
        context = f"{scope} in {label}" + (f", category {category}" if category else "")
        if intent == "total_revenue":
            return f"Posted revenue for {context} was {format_inr(income)}."
        if intent in {"total_expenses", "department_spending"}:
            return f"Posted expenses for {context} were {format_inr(spending)}."
        if intent == "operating_surplus":
            return (f"Operating surplus for {context} was {format_inr(income - spending)} "
                    f"from {format_inr(income)} revenue and {format_inr(spending)} expenses.")
        if intent in BUDGET_INTENTS:
            budget = self._budget(ledger, department, category, period)
            if intent == "budget_status":
                utilization = f" ({money(100 * spending / budget):.2f}% used)" if budget else ""
                balance = budget - spending
                measure = "remaining" if balance >= 0 else "over budget"
                return (f"{context} spent {format_inr(spending)} of {format_inr(budget)}{utilization}, "
                        f"with {format_inr(abs(balance))} {measure}.")
            if self.forecaster is None or period.start != ledger.as_of.replace(day=1) or end == period.end:
                raise QueryUnavailable("Overspending projections require a local forecaster and an open budget month.")
            try:
                result = predict_budget(self.forecaster, self._forecast_records(ledger, department),
                                        department, budget, ledger.as_of)
            except ValueError as error:
                raise QueryUnavailable("The supplied department history is insufficient for an overspending projection.") from error
            return (f"{result['risk_status']} for {context}. Projected month-end expenses are "
                    f"{format_inr(result['projected_expenses_inr'])} against {format_inr(budget)} allocated, "
                    f"with {format_inr(result['projected_overspend_inr'])} projected overspend. {result['recommended_action']}")
        if intent == "monthly_comparison":
            if period.kind != "month" or end != period.end:
                raise QueryUnavailable("Use completed months for an expense comparison.")
            prior = periods[1] if len(periods) == 2 else month_period(period.start - pd.DateOffset(months=1))
            if prior.kind != "month":
                raise QueryUnavailable("The comparison needs two complete months.")
            earlier, _ = self._filter(ledger, prior, department, category, complete=True)
            prior_amounts = posted_expenses(earlier)["amount_inr"]
            before = prior_amounts.sum() if len(prior_amounts) else ZERO
            change = spending - before
            return (f"Posted expenses for {scope} were {format_inr(spending)} in {period.label} and "
                    f"{format_inr(before)} in {prior.label}, a change of {format_inr(change)}.")
        if intent == "anomaly_review":
            return self._anomalies(ledger, department, category, period, end, context)
        if expenses.empty:
            return f"No posted expenses were found for {context}."
        if intent == "top_expenses":
            amounts = sorted(expenses["amount_inr"], reverse=True)[:5]
            return f"Largest posted expenses for {context}: " + ", ".join(map(format_inr, amounts)) + "."
        totals = expenses.groupby(expenses["category"].fillna("Uncategorized"))["amount_inr"].sum()
        totals = totals.sort_values(ascending=False)
        if intent == "category_breakdown":
            details = "; ".join(f"{name}: {format_inr(amount)}" for name, amount in totals.items())
            return f"Posted spending by category for {context}: {details}."
        if intent == "financial_recommendations":
            name, amount = totals.index[0], totals.iloc[0]
            return (f"{name} was the largest posted expense category for {context} at {format_inr(amount)}. "
                    "Review its largest invoices and upcoming commitments for savings opportunities.")
        raise QueryUnavailable("No supported calculation matched the question.")

    def _forecast_records(self, ledger, department):
        # Scope history to the request and retain only explicitly supplied data.
        records = ledger.records.loc[ledger.records["department"].eq(department)].copy()
        records["amount_inr"] = records["amount_inr"].astype(float)
        return records

    def _anomalies(self, ledger, department, category, period, end, context):
        if self.anomaly_detector is None:
            raise QueryUnavailable("No local anomaly detector was supplied.")
        if period.start <= pd.Timestamp(self.anomaly_detector["reference_through"]):
            raise QueryUnavailable("Anomaly review requires dates after the detector’s training cutoff.")
        records = ledger.records
        eligible = records.loc[records["date"].le(end) & records["transaction_type"].eq("expense")]
        if eligible.empty or eligible["date"].min() >= period.start:
            raise QueryUnavailable("No earlier authorized expense records are available for anomaly review.")
        history_features = transform_expenses(eligible.reset_index(drop=True))
        scoped = eligible.reset_index(drop=True)
        mask = scoped["date"].ge(period.start) & scoped["transaction_status"].eq("posted")
        if department:
            mask &= scoped["department"].eq(department)
        if category:
            mask &= scoped["category"].eq(category)
        indices = scoped.index[mask]
        if indices.empty:
            return f"No posted expenses were found for anomaly review for {context}."
        features = history_features.loc[indices, list(self.anomaly_detector["feature_schema"])]
        scores = -self.anomaly_detector["pipeline"].score_samples(features)
        flags = scores >= self.anomaly_detector["risk_thresholds"]["High"]
        duplicates = int(features.loc[flags, "potential_duplicate_7d"].sum())
        count = int(np.count_nonzero(flags))
        return (f"The local detector flagged {count} of {len(scores)} posted expenses for review for {context}. "
                f"{duplicates} flagged expenses matched an earlier payment on vendor, department, category and amount. "
                "Verify the source invoices and payment references before acting.")
