"""Extract supported financial scopes and explicit date references."""

import calendar
import re
from dataclasses import dataclass

import pandas as pd

from catalog import DEPARTMENTS, EXPENSES

COMMANDS = {
    "revenue": "total_revenue", "expenses": "total_expenses",
    "operating surplus": "operating_surplus", "department spending": "department_spending",
    "budget status": "budget_status", "overspending risk": "overspending_risk",
    "expense forecast": "expense_forecasting", "anomaly review": "anomaly_review",
    "category breakdown": "category_breakdown", "monthly comparison": "monthly_comparison",
    "top expenses": "top_expenses", "recommendations": "financial_recommendations",
}
_CATEGORY_ALIASES = {"software": "Software and Licenses", "cloud": "Cloud and Infrastructure"}
_MONTH_WORDS = {name.casefold(): index for index, name in enumerate(calendar.month_name) if name}
_MONTH_WORDS.update({name.casefold(): index for index, name in enumerate(calendar.month_abbr) if name})
_MONTH_WORDS["sept"] = 9
_MONTH_NAMES = "|".join(sorted(_MONTH_WORDS, key=len, reverse=True))
_NAMED_MONTH = re.compile(rf"\b({_MONTH_NAMES})\s+(\d{{4}})\b")
_ISO = re.compile(r"\b(\d{4})-(\d{2})(?:-(\d{2}))?\b")
_RELATIVE = re.compile(r"\b(this month|current month|last month|previous month|next month|"
                       r"(?:this|the current) quarter|today|yesterday)\b")
_FOUR_WEEKS = re.compile(r"\b(?:the )?next (?:four|4) (?:full )?weeks\b")


@dataclass(frozen=True)
class Period:
    start: pd.Timestamp
    end: pd.Timestamp
    kind: str

    @property
    def label(self):
        if self.kind == "month":
            return self.start.strftime("%B %Y")
        if self.kind == "day":
            return self.start.date().isoformat()
        return f"{self.start.date().isoformat()} through {self.end.date().isoformat()}"


def month_period(day):
    start = day.replace(day=1)
    return Period(start, start + pd.offsets.MonthEnd(0), "month")


def command_prefix(core):
    match = re.match(r"^(" + "|".join(sorted(COMMANDS, key=len, reverse=True)) + r")(?=$|\s)", core)
    return (COMMANDS[match[1]], match.end()) if match else (None, 0)


def extract_entities(text, reference, department_names, category_names):
    department_catalog = {name.casefold(): name for name in (*DEPARTMENTS, *department_names)}
    category_catalog = {name.casefold(): name for name in (*EXPENSES, *category_names)}
    category_catalog.update({key: value for key, value in _CATEGORY_ALIASES.items() if key not in category_catalog})
    spans = []
    departments, categories, periods = [], [], []

    def named_entities(catalog, values, scope):
        names = sorted(catalog, key=len, reverse=True)
        for match in re.finditer(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b", text):
            if any(left <= match.start() < right for left, right in spans):
                continue
            if scope == "department" and match[0] == "sales" and re.match(
                r"\s+(?:receipts?|revenue|figures)", text[match.end():]
            ):
                continue
            values.append(catalog[match[0]])
            spans.append(match.span())

    named_entities(department_catalog, departments, "department")
    named_entities(category_catalog, categories, "category")
    events = []
    for match in _ISO.finditer(text):
        year, month, day = match.groups()
        start = pd.Timestamp(year=int(year), month=int(month), day=int(day or 1))
        events.append((match.span(), Period(start, start, "day") if day else month_period(start)))
    for match in _NAMED_MONTH.finditer(text):
        events.append((match.span(), month_period(pd.Timestamp(int(match[2]), _MONTH_WORDS[match[1]], 1))))
    for match in _RELATIVE.finditer(text):
        token = match[0]
        if token in ("today", "yesterday"):
            day = reference - pd.Timedelta(days=int(token == "yesterday"))
            period = Period(day, day, "day")
        elif token.endswith("quarter"):
            first = reference.to_period("Q").start_time
            period = Period(first, reference.to_period("Q").end_time.normalize(), "quarter")
        else:
            if token == "previous month" and events:
                # For comparisons the default baseline is relative to the named period.
                continue
            offset = -1 if token in ("last month", "previous month") else 1 if token == "next month" else 0
            period = month_period(reference + pd.DateOffset(months=offset))
        events.append((match.span(), period))
    for span, period in sorted(events, key=lambda event: event[0]):
        spans.append(span)
        if period not in periods:
            periods.append(period)
    for match in re.finditer(r"\bprevious month\b", text):
        spans.append(match.span())
    rolling = _FOUR_WEEKS.search(text)
    if rolling:
        spans.append(rolling.span())
    remainder = list(text)
    for start, end in spans:
        remainder[start:end] = " " * (end - start)
    return list(dict.fromkeys(departments)), list(dict.fromkeys(categories)), periods, bool(rolling), "".join(remainder)
