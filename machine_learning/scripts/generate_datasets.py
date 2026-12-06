"""Generate the Phase 01 FinX datasets with Python's standard library."""

import argparse
import calendar
import csv
import hashlib
import itertools
import json
import random
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from catalog import (
    DEPARTMENTS, DESCRIPTION_STYLES, EXPENSES, PRIORITIES, PROJECTS, REVENUE,
    VENDOR_ENDINGS, VENDOR_ROOTS,
)
from intents import PARTITIONS, build_intents

VERSION = "1.0.0"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "datasets"
MONTHS = tuple(date(year, month, 1) for year in (2024, 2025, 2026)
               for month in range(1, 13)
               if (2024, 12) <= (year, month) <= (2026, 11))
ANOMALIES = ("duplicate_payment", "unusually_large_expense", "unusual_vendor",
             "unexpected_department_category", "abnormal_spending_frequency")
TRANSACTION_FIELDS = ("transaction_id", "date", "department", "transaction_type",
                      "description", "vendor", "amount_inr", "payment_method",
                      "category", "transaction_status")
CATEGORY_VENDORS = {
    category: tuple(
        tuple(f"{VENDOR_ROOTS[index]} {ending}" for ending in VENDOR_ENDINGS[offset:offset + 4])
        for offset in (0, 4, 8)
    )
    for index, category in enumerate((*EXPENSES, *REVENUE))
}


def money(paise):
    return f"{paise // 100}.{paise % 100:02d}" if paise >= 0 else f"-{money(-paise)}"


def partition(month_index):
    return PARTITIONS[0 if month_index < 16 else 1 if month_index < 20 else 2]


def description(rng, category, split, vendor, document_ref):
    if category in EXPENSES:
        phrases, _ = EXPENSES[category]
        item = rng.choice(phrases[split * 2:split * 2 + 2])
    else:
        item = REVENUE[category][split]
    return rng.choice(DESCRIPTION_STYLES[split]).format(
        item=item, project=rng.choice(PROJECTS), vendor=vendor, ref=f"voucher {document_ref}"
    )


def transaction(rng, month, department, category, document_ref):
    split = rng.choices(range(3), (70, 15, 15))[0]
    vendors = CATEGORY_VENDORS[category][split]
    vendor = rng.choices(vendors, (49, 35, 15, 1))[0]
    last_day = calendar.monthrange(month.year, month.month)[1]
    day = rng.randint(1, last_day)
    payment = rng.choices(("NEFT", "UPI", "Corporate Card", "RTGS"), (54, 12, 27, 7))[0]
    if category == "Payroll":
        day, payment = last_day - 1, "NEFT"
    elif category == "Rent and Utilities":
        day = rng.randint(1, 5)
    elif category == "Software and Licenses":
        day = rng.choice((3, 7, 15, 21, day))
    elif category == "Cloud and Infrastructure":
        day = rng.choice((5, 8, 12, day))
    return {
        "date": month.replace(day=day).isoformat(),
        "department": department,
        "transaction_type": "expense" if category in EXPENSES else "income",
        "description": description(rng, category, split, vendor, document_ref),
        "vendor": vendor,
        "payment_method": payment,
        "category": category,
        "transaction_status": rng.choices(("posted", "pending", "voided"), (97, 2, 1))[0],
    }


def monthly_expenses(rng, month, index, department, salaries, next_ref):
    budget, headcount = DEPARTMENTS[department]
    quarter_end = month.month in (3, 6, 9, 12)
    campaign = department == "Marketing" and month.month in (3, 9, 11)
    inflation = 1.004 ** index
    category_options = tuple(category for category in EXPENSES if category != "Payroll")
    weights = [5 if category in PRIORITIES[department] else 0.65 for category in category_options]
    if campaign:
        weights[category_options.index("Marketing and Advertising")] *= 2.4
    count = 60 + round(470 * headcount / 250) + rng.randint(-9, 9)
    count += 5 * quarter_end + 11 * campaign
    payroll = []
    for salary in salaries:
        row = transaction(rng, month, department, "Payroll", next(next_ref))
        row["transaction_status"] = "posted"
        payroll.append((row, round(salary * inflation * 100)))
    recurring = []
    for category, share, day in (("Rent and Utilities", 0.055, 3),
                                 ("Software and Licenses", 0.035, 7)):
        reference = next(next_ref)
        row = transaction(rng, month, department, category, reference)
        group = tuple(DEPARTMENTS).index(department) % len(PARTITIONS)
        vendor = CATEGORY_VENDORS[category][group][0]
        row.update(date=month.replace(day=day).isoformat(), vendor=vendor,
                   description=description(rng, category, group, vendor, reference),
                   transaction_status="posted")
        recurring.append((row, round(budget * share * inflation * 100)))
    purchases = []
    for category in rng.choices(category_options, weights, k=count - len(recurring)):
        row = transaction(rng, month, department, category, next(next_ref))
        _, typical = EXPENSES[category]
        variation = rng.lognormvariate(-0.20, 0.80 if category != "Rent and Utilities" else 0.30)
        purchases.append((row, typical * variation))
    spending_factor = rng.uniform(0.82, 1.10) + 0.07 * quarter_end + 0.14 * campaign
    target = budget * spending_factor * inflation * 100
    fixed = payroll + recurring
    discretionary = target - sum(amount for _, amount in fixed)
    scale = discretionary / sum(weight for _, weight in purchases)
    return fixed + [(row, max(100, round(weight * scale))) for row, weight in purchases]


def inject_anomalies(rng, month, ordinary, next_ref):
    # Select posted non-payroll expenses. Originals stay in ordinary.
    candidates = [(row, amount) for row, amount in ordinary
                  if row["transaction_status"] == "posted" and row["category"] != "Payroll"
                  and row["vendor"] != CATEGORY_VENDORS[row["category"]][vendor_split(row)][-1]]
    samples = rng.sample(candidates, 25)
    for kind in ANOMALIES:
        if kind == "abnormal_spending_frequency":
            original, amount = samples.pop()
            burst_day = month.replace(day=rng.randint(1, 20)).isoformat()
            split = vendor_split(original)
            for _ in range(6):
                row = dict(original, date=burst_day)
                row["description"] = description(
                    rng, row["category"], split, row["vendor"], next(next_ref)
                )
                yield row, round(amount * rng.uniform(0.84, 1.19)), kind
            continue
        for _ in range(6):
            original, amount = samples.pop()
            row = original.copy()
            if kind == "unusually_large_expense":
                amount = round(amount * rng.uniform(2.2, 4.2))
            elif kind == "unusual_vendor":
                split = vendor_split(row)
                row["vendor"] = CATEGORY_VENDORS[row["category"]][split][-1]
                row["description"] = description(
                    rng, row["category"], split, row["vendor"], next(next_ref)
                )
            elif kind == "unexpected_department_category":
                alternatives = [department for department, preferred in PRIORITIES.items()
                                if department != row["department"] and row["category"] not in preferred]
                row["department"] = rng.choice(alternatives)
            yield row, amount, kind


def vendor_split(row):
    return next(index for index, vendors in enumerate(CATEGORY_VENDORS[row["category"]])
                if row["vendor"] in vendors)


def build_transactions(rng):
    next_ref = itertools.count(10400)
    salaries = {}
    for department, (budget, headcount) in DEPARTMENTS.items():
        weights = [rng.lognormvariate(0, 0.25) for _ in range(headcount)]
        salaries[department] = [budget * 0.58 * weight / sum(weights) for weight in weights]
    budgets = {}
    result = []
    for index, month in enumerate(MONTHS):
        month_key = month.strftime("%Y-%m")
        ordinary = []
        for department, (budget, _) in DEPARTMENTS.items():
            seasonal = 1.08 if department == "Marketing" and month.month in (3, 9, 11) else 1
            budgets[month_key, department] = round(
                budget * (1.003 ** index) * rng.uniform(0.95, 1.06) * seasonal * 100
            )
            ordinary.extend(monthly_expenses(rng, month, index, department, salaries[department], next_ref))
        result.extend((row, amount, "none") for row, amount in ordinary)
        result.extend(inject_anomalies(rng, month, ordinary, next_ref))
        for category in rng.choices(tuple(REVENUE), (55, 28, 17), k=20):
            department = rng.choices(("Sales", "Operations", "Engineering"), (65, 23, 12))[0]
            row = transaction(rng, month, department, category, next(next_ref))
            quarter_factor = 1.15 if month.month in (3, 6, 9, 12) else 1
            amount = round(365_000 * 100 * 1.008 ** index * quarter_factor
                           * rng.lognormvariate(-0.18, 0.55))
            result.append((row, amount, "none"))
    rng.shuffle(result)
    result.sort(key=lambda item: item[0]["date"])
    transactions, labels = [], []
    actuals = defaultdict(int)
    for number, (row, amount, kind) in enumerate(result, 1):
        transaction_id = f"TX-{number:06d}"
        row.update(transaction_id=transaction_id, amount_inr=money(amount))
        transactions.append(row)
        if row["transaction_type"] == "expense":
            labels.append({"transaction_id": transaction_id, "is_anomaly": int(kind != "none"),
                           "anomaly_type": kind})
            if row["transaction_status"] == "posted":
                actuals[row["date"][:7], row["department"]] += amount

    budget_rows = []
    for (month, department), allocated in budgets.items():
        actual = actuals[month, department]
        # Round utilization to the nearest hundredth of a percentage point.
        utilization = (actual * 20_000 + allocated) // (2 * allocated)
        budget_rows.append({"month": month, "department": department,
                            "allocated_budget_inr": money(allocated), "actual_expenses_inr": money(actual),
                            "remaining_budget_inr": money(allocated - actual),
                            "utilization_pct": money(utilization),
                            "overspending_status": "over_budget" if actual > allocated else "within_budget"})
    return transactions, budget_rows, labels


def distribution(rows, key):
    return dict(Counter(row[key] for row in rows))


def generate(output_dir, seed=42):
    rng = random.Random(seed)
    transactions, budgets, labels = build_transactions(rng)
    intents = build_intents(rng, MONTHS)
    output_dir.mkdir(parents=True, exist_ok=True)
    tables = {
        "corporate_transactions.csv": transactions,
        "department_budgets.csv": budgets,
        "anomaly_ground_truth.csv": labels,
        "financial_intents.csv": intents,
    }
    hashes = {}
    for name, rows in tables.items():
        path = output_dir / name
        fields = TRANSACTION_FIELDS if name == "corporate_transactions.csv" else tuple(rows[0])
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()

    periods = {}
    for index, month in enumerate(MONTHS):
        split = partition(index)
        bounds = periods.setdefault(split, {"start": month.isoformat()})
        bounds["end"] = month.replace(day=calendar.monthrange(month.year, month.month)[1]).isoformat()
    monthly_counts = Counter(row["date"][:7] for row in transactions)
    for bounds in periods.values():
        bounds["transaction_rows"] = sum(count for month, count in monthly_counts.items()
                                         if bounds["start"][:7] <= month <= bounds["end"][:7])
    vendor_groups = {split: [vendor for groups in CATEGORY_VENDORS.values() for vendor in groups[index]]
                     for index, split in enumerate(PARTITIONS)}
    vendor_counts = Counter(row["vendor"] for row in transactions)
    metadata = {
        "dataset_version": VERSION, "seed": seed, "currency": "INR",
        "fictional_company": "Veyran Circuit Systems", "employee_count": sum(n for _, n in DEPARTMENTS.values()),
        "baseline_monthly_budget_inr": {department: amount for department, (amount, _) in DEPARTMENTS.items()},
        "date_range": {"start": periods["train"]["start"], "end": periods["test"]["end"]},
        "row_counts": {name: len(rows) for name, rows in tables.items()},
        "distributions": {
            "transaction_type": distribution(transactions, "transaction_type"),
            "department": distribution(transactions, "department"),
            "category": distribution(transactions, "category"),
            "transaction_month": dict(monthly_counts),
            "payment_method": distribution(transactions, "payment_method"),
            "transaction_status": distribution(transactions, "transaction_status"),
            "budget_status": distribution(budgets, "overspending_status"),
            "anomaly_type": distribution(labels, "anomaly_type"),
            "anomaly_rate_pct_of_expenses": round(100 * sum(row["is_anomaly"] for row in labels) / len(labels), 4),
            "intent": distribution(intents, "intent"),
            "intent_split": distribution(intents, "split"),
        },
        "splits": {
            "chronological": periods,
            "transaction_nlp": {
                split: {"vendor_group": vendors, "description_family": f"style-group-{index + 1}",
                        "transaction_rows": sum(vendor_counts[vendor] for vendor in vendors)}
                for index, (split, vendors) in enumerate(vendor_groups.items())
            },
            "intent": {"group_column": "paraphrase_family", "partition_column": "split",
                       "families_per_intent": {"train": 4, "validation": 1, "test": 1}},
        },
        "budget_actuals": "Sum of posted expense transactions by department and month, including anomalies.",
        "sha256": hashes,
        "limitations": [
            "One fictional company and currency, scripted seasonality and simplified financial records.",
            "Curated phrase and intent families differ from real vendor invoices and user questions.",
            "Injected irregularities and their base rate do not represent real fraud incidence.",
            "Forecast evaluation has only two annual cycles. Synthetic metrics do not establish production quality.",
        ],
    }
    (output_dir / "dataset_metadata.json").write_text(
        json.dumps(metadata, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return metadata


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    metadata = generate(args.output_dir, args.seed)
    for name, count in metadata["row_counts"].items():
        print(f"{name}: {count:,} rows")
    print(f"Metadata: {args.output_dir / 'dataset_metadata.json'}")


if __name__ == "__main__":
    main()
