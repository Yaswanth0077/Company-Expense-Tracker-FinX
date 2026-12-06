"""Financial results computed exclusively by local read-only functions."""

from datetime import timedelta

import pandas as pd
from fastapi import HTTPException


def table(title, rows):
    columns = list(rows[0]) if rows else []
    return {"title": title, "columns": columns, "rows": [[str(row.get(key)) if row.get(key) is not None else None
                                                         for key in columns] for row in rows]}


class FinancialTools:
    def __init__(self, departments, records, budgets, forecast, anomalies):
        self.departments = departments
        self._records = records
        self._budgets = budgets
        self._forecast = forecast
        self._anomalies = anomalies

    def execute(self, name, args):
        from main import WhatIfRequest, analyze_transactions, month_bounds, project_scenario, summarize
        department = None
        if args.department:
            department = next((item for item in self.departments
                               if item.casefold() == args.department.strip().casefold()), None)
            if department is None:
                raise ValueError("Unknown department.")
        months = sorted(set(args.months)) if hasattr(args, "months") else [args.month]
        for month in months:
            month_bounds(month)
        scope = department or "Company"
        if name == "financial_summary":
            summaries = [(month, summarize(self._records(month, department))) for month in months]
            return table(f"Recorded results · {scope}", [
                {"Month": month, "Revenue (INR)": result.total_income,
                 "Expenses (INR)": result.total_expenses, "Profit / loss (INR)": result.net_profit,
                 "Revenue change vs prior row (INR)": result.total_income - summaries[index - 1][1].total_income if index else None,
                 "Expense change vs prior row (INR)": result.total_expenses - summaries[index - 1][1].total_expenses if index else None,
                 "Profit change vs prior row (INR)": result.net_profit - summaries[index - 1][1].net_profit if index else None}
                for index, (month, result) in enumerate(summaries)
            ])
        if name == "budget_status":
            return table("Budget allocations and actual expenses", [
                {"Month": month, "Scope": budget["department"], "Allocated (INR)": budget["allocated_budget_inr"],
                 "Actual expense (INR)": budget["actual_expenses_inr"], "Status": budget.get("status", "Recorded")}
                for month in months for budget in self._budgets(month)
                if (not department or budget["department"] == department)
            ][:32])
        if name == "category_analysis":
            breakdown = analyze_transactions(self._records(args.month, department), args.month)["category_breakdown"]
            if not breakdown:
                raise HTTPException(422, "No recorded expenses for the requested category analysis.")
            return table(f"Expense categories · {scope} · {args.month}", [
                {"Category": row["category"], "Expenses (INR)": row["amount"], "Share (%)": row["percent_of_expenses"]}
                for row in breakdown[:12]
            ])
        if name == "simulate_what_if":
            fields = args.model_dump(exclude={"department"})
            if not any(fields[key] for key in ("income_change_percent", "expense_change_percent", "extra_expense", "hiring_cost")):
                raise HTTPException(422, "What change to revenue, expenses, or hiring would you like to simulate?")
            result = project_scenario(WhatIfRequest(**fields), summarize(self._records(args.month, department)))
            return table(f"What-if scenario · {scope} · {args.month}", [
                {"Baseline profit (INR)": result.baseline_profit, "Simulated revenue (INR)": result.projected_income,
                 "Simulated expense (INR)": result.projected_expenses, "Simulated profit (INR)": result.projected_profit}
            ])
        if not department:
            raise HTTPException(422, "Choose a department for forecasts or anomaly review.")
        if name == "forecast_expenses":
            rows = self._forecast(args.month, department)
            return table(f"Forecast · {department} · Synthetic-trained model", [
                {"Week starting": str(row["week_start"])[:10], "Forecast expense (INR)": round(row["forecast_inr"], 2)}
                for row in rows
            ])
        result = self._anomalies(args.month, department)
        return table(f"Anomaly review · {department} · Synthetic-trained model", [
            {"Month": args.month, "Flagged for review": result["flagged"],
             "Scope": "Flags indicate unusually patterned transactions."}
        ])


def demo_tools(service, ledger):
    from main import month_bounds

    def rows(month):
        start, end = (pd.Timestamp(item) for item in month_bounds(month))
        if start < ledger.coverage_start or start > ledger.as_of:
            raise HTTPException(422, "That month is outside the synthetic demo. Use an available demo period.")
        return ledger.records.loc[ledger.records["date"].ge(start) & ledger.records["date"].lt(end)
                                  & ledger.records["transaction_status"].eq("posted")]

    def records(month, department):
        frame = rows(month)
        if department:
            frame = frame.loc[frame["department"].eq(department)]
        return frame[["category", "amount_inr", "transaction_type"]].rename(
            columns={"amount_inr": "amount", "transaction_type": "type"}).to_dict("records")

    def budgets(month):
        spend = rows(month)
        spend = spend.loc[spend["transaction_type"].eq("expense")].groupby("department")["amount_inr"].sum()
        items = ledger.budgets.loc[ledger.budgets["month"].eq(month)]
        return [{"department": "Company", "allocated_budget_inr": items["allocated_budget_inr"].sum(),
                 "actual_expenses_inr": spend.sum()},
                *({"department": row.department, "allocated_budget_inr": row.allocated_budget_inr,
                   "actual_expenses_inr": spend.get(row.department, 0)} for row in items.itertuples(index=False))]

    def forecast(month, department):
        rows(month)
        cutoff = min(month_bounds(month)[1] - timedelta(days=1), ledger.as_of.date())
        return service.demo_forecast(department, cutoff)

    def anomalies(month, department):
        rows(month)
        start, end = month_bounds(month)
        return service.demo_anomalies(department, pd.Timestamp(start), min(ledger.as_of, pd.Timestamp(end - timedelta(days=1))), 1)

    return FinancialTools(ledger.departments, records, budgets, forecast, anomalies)
