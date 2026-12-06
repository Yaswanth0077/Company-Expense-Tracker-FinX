"""Financial results computed exclusively by local read-only functions."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

import pandas as pd
from fastapi import HTTPException


def table(title, rows):
    columns = list(rows[0]) if rows else []
    return {"title": title, "columns": columns, "rows": [[str(row.get(key)) if row.get(key) is not None else None
                                                         for key in columns] for row in rows]}


class FinancialTools:
    def __init__(self, departments, records, budgets, forecast, anomalies, *, available_months, default_month, classify):
        self.departments = departments
        self._records = records
        self._budgets = budgets
        self._forecast = forecast
        self._anomalies = anomalies
        self.available_months = tuple(sorted(set(available_months)))
        self.default_month = default_month
        self._classify = classify

    def periods(self, args):
        months = getattr(args, "months", None)
        month = getattr(args, "month", None)
        last = getattr(args, "last_months", None)
        ending = getattr(args, "ending_month", None)
        start, end = getattr(args, "start_date", None), getattr(args, "end_date", None)
        year, quarter = getattr(args, "year", None), getattr(args, "quarter", None)
        all_time = getattr(args, "all_time", False)
        if (sum(bool(value) for value in (months, month, last, start or end, year, all_time)) > 1
                or (ending and not last) or (quarter and not year) or bool(start) != bool(end)
                or (start and start > end)):
            raise HTTPException(422, "Choose one valid period specification.")
        if all_time:
            months = self.available_months
        elif last:
            months = [item for item in self.available_months if not ending or item <= ending][-last:]
        elif start or year:
            first = start.strftime("%Y-%m") if start else f"{year:04d}-{(quarter or 1) * 3 - 2:02d}"
            final = end.strftime("%Y-%m") if end else f"{year:04d}-{quarter * 3 if quarter else 12:02d}"
            months = [item for item in self.available_months if first <= item <= final]
        elif months is None:
            months = [month or self.default_month]
        if not months or any(not item or (self.available_months and item not in self.available_months) for item in months):
            raise HTTPException(422, "No available reporting data matches the requested period.")
        return sorted(set(months))

    def execute(self, name, args):
        from main import WhatIfRequest, month_bounds, project_scenario, summarize
        if name == "classify_expense":
            result = self._classify(args.description)
            return table("Expense classification", [
                {"Category": result["category"], "Review": "Manual review" if result["manual_review"] else None}])
        department = None
        if args.department:
            department = next((item for item in self.departments
                               if item.casefold() == args.department.strip().casefold()), None)
            if department is None:
                raise ValueError("Unknown department.")
        if name == "reporting_periods":
            return table("Available reporting periods", [
                {"Month": month, "Selected": "Yes" if month == self.default_month else None}
                for month in self.available_months])
        months = self.periods(args)
        for month in months:
            month_bounds(month)
        scope = department or "Company"

        def records(month):
            rows = self._records(month, department)
            if getattr(args, "start_date", None):
                start, end = args.start_date.isoformat(), args.end_date.isoformat()
                return [row for row in rows if start <= str(row["transaction_date"])[:10] <= end]
            return rows

        if name == "financial_summary":
            groups = defaultdict(list)
            grouping = getattr(args, "group_by", None)
            for month in months:
                year, month_number = month.split("-")
                key = (year if grouping == "year" else f"{year}-Q{(int(month_number) - 1) // 3 + 1}"
                       if grouping == "quarter" else "Total" if grouping == "total" else month)
                groups[key].extend(records(month))
            summaries = [(key, summarize(rows)) for key, rows in groups.items()]
            result = table(f"Recorded results · {scope}", [
                {"Month": month, "Revenue (INR)": result.total_income,
                 "Expenses (INR)": result.total_expenses, "Profit / loss (INR)": result.net_profit,
                 "Revenue change vs prior row (INR)": result.total_income - summaries[index - 1][1].total_income if index else None,
                 "Expense change vs prior row (INR)": result.total_expenses - summaries[index - 1][1].total_expenses if index else None,
                 "Profit change vs prior row (INR)": result.net_profit - summaries[index - 1][1].net_profit if index else None,
                 "Posted transactions": len(groups[month])}
                for index, (month, result) in enumerate(summaries)
            ])
            if getattr(args, "start_date", None):
                result["title"] += f" · {args.start_date} to {args.end_date}"
            ranking = getattr(args, "ranking", None)
            result["findings"] = [{
                "finding": "Totals for selected periods", "from_period": months[0], "to_period": months[-1],
                "revenue_inr": str(sum(summary.total_income for _, summary in summaries)),
                "expenses_inr": str(sum(summary.total_expenses for _, summary in summaries)),
                "surplus_inr": str(sum(summary.net_profit for _, summary in summaries)),
            }]
            if ranking:
                metric = getattr(args, "metric", None) or "expenses"
                index = {"revenue": 1, "expenses": 2, "surplus": 3}[metric]
                extreme = (max if ranking == "highest" else min)(Decimal(row[index]) for row in result["rows"])
                result["rows"] = [row for row in result["rows"] if Decimal(row[index]) == extreme]
                result["findings"].extend({"finding": ranking + " " + metric, "period": row[0], "value_inr": row[index]}
                                          for row in result["rows"])
            result["chart"] = {"title": result["title"], "labels": [row[0] for row in result["rows"]],
                               "series": [{"name": result["columns"][index], "values": [float(row[index]) for row in result["rows"]]}
                                          for index in (1, 2, 3)]}
            if grouping and grouping != "month":
                result["columns"][0] = "Period"
            return result
        if name == "budget_status":
            partial = getattr(args, "start_date", None) is not None

            def budgets(month):
                entries = self._budgets(month)
                if not partial:
                    return entries
                spend = defaultdict(Decimal)
                for row in records(month):
                    if row["type"] == "expense":
                        spend[row["department"]] += row["amount"]
                return [budget_row(item["department"], item["allocated_budget_inr"],
                                   sum(spend.values()) if item["department"] == "Company" else spend[item["department"]])
                        for item in entries]

            result = table("Budget allocations and actual expenses", [
                {"Month": month, "Scope": budget["department"], "Allocated (INR)": budget["allocated_budget_inr"],
                 "Actual expense (INR)": budget["actual_expenses_inr"], "Status": budget.get("status", "Recorded"),
                 "Utilization (%)": budget.get("utilization"), "Over budget (INR)": budget.get("over_budget")}
                for month in months for budget in budgets(month)
                if (not department or budget["department"] == department)
                and (not getattr(args, "exceeded_only", False)
                     or (budget["department"] != "Company" and budget.get("status") == "Exceeded"))
            ])
            if partial:
                result["title"] += f" · {args.start_date} to {args.end_date} actuals vs full monthly budgets"
            if getattr(args, "exceeded_only", False):
                result["findings"] = [{"finding": "Department budget overruns", "count": len(result["rows"])}]
                if result["rows"]:
                    result["recommendations"] = ["Review the largest department overruns against their recorded expense categories."]
            return result
        if name in {"category_analysis", "department_analysis"}:
            dimension = "category" if name == "category_analysis" else "department"
            monthly = getattr(args, "monthly", False)
            totals = defaultdict(lambda: defaultdict(Decimal))
            for month in months:
                amounts = totals[month if monthly else "Total"]
                for row in records(month):
                    if row["type"] == "expense":
                        amounts[row[dimension]] += Decimal(str(row["amount"]))
            labels = set().union(*(amounts.keys() for amounts in totals.values()))
            rows = []
            previous = None
            for period, amounts in totals.items():
                total = sum(amounts.values())
                for label in sorted(labels, key=lambda label: (-amounts.get(label, 0), label)):
                    amount = amounts.get(label, Decimal(0))
                    rows.append({**({"Month": period} if monthly else {}), dimension.title(): label,
                                 "Expenses (INR)": amount,
                                 "Share (%)": round(100 * amount / total, 2) if total else None,
                                 "Change vs prior row period (INR)": amount - previous.get(label, 0) if previous is not None else None})
                previous = amounts
            result = table(f"Expense {dimension} contributions · {scope} · {months[0]} to {months[-1]}", rows)
            if monthly and len(totals) > 1 and labels:
                start, end = list(totals)[-2:]
                deltas = {label: totals[end].get(label, 0) - totals[start].get(label, 0) for label in labels}
                result["findings"] = [{"finding": label, "from_period": start, "to_period": end,
                                       "expense_change_inr": str(deltas[label])}
                                      for label in sorted(labels, key=lambda label: (-abs(deltas[label]), label))[:5]]
                result["recommendations"] = ["Review invoices in the categories or departments with the largest changes."]
            return result
        if name == "simulate_what_if":
            fields = args.model_dump(exclude={"department"})
            fields["month"] = months[0]
            if not any(fields[key] for key in ("income_change_percent", "expense_change_percent", "extra_expense", "hiring_cost")):
                raise HTTPException(422, "What change to revenue, expenses, or hiring would you like to simulate?")
            result = project_scenario(WhatIfRequest(**fields), summarize(records(months[0])))
            return table(f"What-if scenario · {scope} · {months[0]}", [
                {"Baseline profit (INR)": result.baseline_profit, "Simulated revenue (INR)": result.projected_income,
                 "Simulated expense (INR)": result.projected_expenses, "Simulated profit (INR)": result.projected_profit}
            ])
        if name == "forecast_expenses":
            try:
                rows = self._forecast(months[0], department)
            except ValueError as error:
                raise HTTPException(422, "Insufficient spending history for a forecast at that cutoff.") from error
            return table(f"Forecast · {scope} · Synthetic-trained model", [
                {"Week starting": str(row["week_start"])[:10], "Forecast expense (INR)": round(row["forecast_inr"], 2)}
                for row in rows
            ])
        result = self._anomalies(months[0], department)
        review = table(f"Anomaly review · {scope} · Synthetic-trained model", [
            {"Month": months[0], "Flagged for review": result["flagged"],
             "Scope": "Flags indicate unusually patterned transactions."}
        ])
        review["findings"] = [{"finding": "Unusual posted expenses", "scored": result.get("scored"), "flagged": result["flagged"]}]
        if result.get("transactions"):
            review["recommendations"] = ["Review flagged expenses against invoices and payment records."]
            review["detail"] = table("Flagged expenses for review", [
                {"Date": row["date"], "Category": row["category"], "Amount (INR)": row["amount_inr"],
                 "Anomaly score": row.get("anomaly_score"), "Review indicators": ", ".join(row.get("supporting_indicators", []))}
                for row in result["transactions"]])
        return review


def budget_row(department, allocated, actual):
    status = ("No allocation" if allocated is None else "Exceeded" if actual > allocated
              else "Watch" if allocated and actual >= allocated * Decimal("0.8") else "On track")
    return {"department": department, "allocated_budget_inr": allocated, "actual_expenses_inr": actual,
            "status": status, "utilization": round(100 * actual / allocated, 2) if allocated else None,
            "over_budget": max(actual - allocated, 0) if allocated is not None else None}


def demo_tools(service, ledger, default_month):
    from main import month_bounds

    available = set(ledger.records["date"].dt.strftime("%Y-%m")) | set(ledger.budgets["month"])

    def rows(month):
        start, end = (pd.Timestamp(item) for item in month_bounds(month))
        if month not in available:
            raise HTTPException(422, "That month is outside the synthetic demo. Use an available demo period.")
        return ledger.records.loc[ledger.records["date"].ge(start) & ledger.records["date"].lt(end)
                                  & ledger.records["transaction_status"].eq("posted")]

    def records(month, department):
        frame = rows(month)
        if department:
            frame = frame.loc[frame["department"].eq(department)]
        return frame[["date", "department", "category", "amount_inr", "transaction_type"]].rename(
            columns={"date": "transaction_date", "amount_inr": "amount", "transaction_type": "type"}).to_dict("records")

    def budgets(month):
        spend = rows(month)
        spend = spend.loc[spend["transaction_type"].eq("expense")].groupby("department")["amount_inr"].sum()
        items = ledger.budgets.loc[ledger.budgets["month"].eq(month)]
        allocations = items.groupby("department")["allocated_budget_inr"].sum()
        return [budget_row("Company", allocations.sum() if not allocations.empty else None, spend.sum()),
                *(budget_row(name, allocations.get(name), spend.get(name, 0)) for name in ledger.departments)]

    def forecast(month, department):
        cutoff = min(month_bounds(month)[1] - timedelta(days=1), ledger.as_of.date())
        if department:
            return service.demo_forecast(department, cutoff)
        by_week = defaultdict(float)
        for name in ledger.departments:
            for row in service.demo_forecast(name, cutoff):
                by_week[row["week_start"]] += row["forecast_inr"]
        return [{"week_start": week, "forecast_inr": total} for week, total in sorted(by_week.items())]

    def anomalies(month, department):
        start, end = month_bounds(month)
        return service.demo_anomalies(department, pd.Timestamp(start), min(ledger.as_of, pd.Timestamp(end - timedelta(days=1))), 8)

    return FinancialTools(ledger.departments, records, budgets, forecast, anomalies,
                          available_months=available, default_month=default_month, classify=service.classify_expense)
