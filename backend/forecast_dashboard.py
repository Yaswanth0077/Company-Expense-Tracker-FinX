"""Read-only forecast dashboard over the synthetic ledger."""
from datetime import timedelta
from decimal import Decimal
import json

from openai import APIError

from conversation import groq_client
from expense_forecast import posted_expenses, project_month_end, weekly_panel


def dashboard(service, scope, cutoff):
    ledger = service.demo_ledger()
    departments = ledger.departments if scope == "company" else (scope,)
    totals = {}
    for name in departments:
        for row in service.demo_forecast(name, cutoff):
            week = row["week_start"].date()
            totals[week] = totals.get(week, 0) + row["forecast_inr"]
    forecasts = [{"week_start": week, "week_end": week + timedelta(days=6),
                  "forecast_inr": round(value, 2)} for week, value in sorted(totals.items())]
    expenses = posted_expenses(ledger.records)
    expenses["amount_inr"] = expenses["amount_inr"].astype(float)
    history = weekly_panel(expenses, departments, ledger.coverage_start, cutoff).sum(axis=1).tail(12)
    allocations = ledger.budgets.loc[ledger.budgets["month"].eq(cutoff.strftime("%Y-%m"))]
    budgets = allocations.groupby("department")["allocated_budget_inr"].sum().to_dict()
    budget = None
    if all(name in budgets for name in departments):
        projections = project_month_end(service.require("expense_forecaster"), expenses, budgets, cutoff, departments)
        budget = {key: round(sum(p[key] for p in projections), 2) for key in (
            "actual_to_date_inr", "forecast_remaining_inr", "projected_expenses_inr", "allocated_budget_inr")}
        allocated, projected = budget["allocated_budget_inr"], budget["projected_expenses_inr"]
        budget.update(month=cutoff.strftime("%Y-%m"),
                      utilization=round(100 * projected / allocated, 2) if allocated else None,
                      overspend=max(0, round(projected - allocated, 2)),
                      risk="Projected overspend" if projected > allocated else "Watch" if allocated and projected >= .8 * allocated else "On track")
    total = sum(Decimal(str(row["forecast_inr"])) for row in forecasts)
    report = service.metrics()["models"]["expense_forecaster"]["metrics"]
    return {"forecast_total_inr": str(total), "average_inr": str(round(total / len(forecasts), 2)),
            "peak": max(forecasts, key=lambda row: row["forecast_inr"]), "forecasts": forecasts,
            "history": [{"week_start": week.date(), "week_end": week.date() + timedelta(days=6),
                         "actual_inr": round(value, 2)} for week, value in history.items()],
            "budget": budget, "model": report["selected_model"] if report else None,
            "test_metrics": report["test"] if report else None,
            "training_end": service.require("expense_forecaster")["training_end"]}


def interpret(data, setting):
    from conversation import _safe_prose

    budget = data["budget"]
    observation = "The largest upcoming expense forecast is shown in the peak-week card."
    action = ("Review upcoming commitments before approving discretionary expenses."
              if budget and budget["risk"] != "On track"
              else "Compare the highest forecast week with scheduled payments and monitor actual spending.")
    if not budget:
        observation += " No complete monthly budget is recorded for this scope."
    fallback = {"provider": "local", "observation": observation, "recommendation": action}
    client, model = groq_client(setting)
    if not client:
        return fallback
    facts = {key: data[key] for key in ("forecasts", "budget", "peak")}
    try:
        response = client.chat.completions.create(model=model, max_completion_tokens=350,
            messages=[{"role": "system", "content": "Give one brief qualitative observation grounded in these synthetic forecasts and budget only. Avoid numbers, dates, invented causes and promises."},
                      {"role": "user", "content": json.dumps(facts, default=str)}])
        prose = _safe_prose(response.choices[0].message.content) if response.choices else ""
        if prose:
            return {**fallback, "observation": prose, "provider": "groq"}
    except APIError:
        pass
    return fallback
