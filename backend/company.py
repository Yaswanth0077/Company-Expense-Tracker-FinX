"""Company-only ledger operations. Every storage request carries the user's JWT."""

import csv
import hashlib
import io
import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

import pandas as pd
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from postgrest import APIError, SyncPostgrestClient
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from main import (MONTH_PATTERN, TransactionCreate, WhatIfRequest, analyze_transactions,
                  authenticated_user_id, execute_transaction_query, generate_financial_narrative,
                  get_ml_service, month_bounds, project_scenario, real_data_enabled, setting, summarize, to_money)
from anomaly_features import describe_anomaly, transform_expenses
from expense_forecast import forecast_department_expenses, predict_budget
from finx_analyst import AuthorizedLedger
from conversation import History, converse, org_allowed
from financial_tools import FinancialTools

router = APIRouter(prefix="/api/company")
COLUMNS = ("transaction_date", "type", "amount", "category", "description", "department", "vendor")
MODEL_NOTE = "Trained on synthetic data. Predictions are estimates for review."
FIELDS = "id,user_id,type,amount,category,description,transaction_date,department_id,vendor"


@dataclass
class CompanyScope:
    db: object
    organization: str
    user: str
    role: str

    def rows(self, table, columns="*", **filters):
        query = self.db.table(table).select(columns).eq("organization_id", self.organization)
        for key, value in filters.items():
            query = query.eq(key, value)
        return execute_transaction_query(query)

    def records(self, start, end):
        query = (self.db.table("transactions").select(FIELDS).eq("organization_id", self.organization)
                 .gte("transaction_date", start.isoformat()).lt("transaction_date", end.isoformat())
                 .order("transaction_date").order("id"))
        records = []
        for offset in range(0, 100_000, 500):
            page = execute_transaction_query(query.range(offset, offset + 499))
            records.extend(page)
            if len(page) < 500:
                return records
        raise HTTPException(413, "Choose a smaller reporting period.")

    def departments(self):
        return {row["id"]: row["name"] for row in self.rows("departments", "id,name")}


def user_storage(token):
    url, key = setting("SUPABASE_URL"), setting("SUPABASE_SERVICE_KEY")
    if not url or not key:
        raise HTTPException(503, "Company storage is not configured.")
    return SyncPostgrestClient(url.rstrip("/") + "/rest/v1",
                               headers={"apikey": key, "Authorization": f"Bearer {token}"})


@router.get("/account")
def account(authorization: str | None = Header(default=None)):
    user = authenticated_user_id(authorization)
    with user_storage(authorization.split(None, 1)[1].strip()) as db:
        try:
            profile = db.rpc("finx_account", {}).execute().data
        except APIError as error:
            if error.code in {"PGRST202", "42883"}:
                raise HTTPException(503, "Sign-in succeeded, but company onboarding is unavailable. Ask the administrator to apply the FinX account migration.") from error
            if error.code == "42501":
                raise HTTPException(403, "Email verification or access to company onboarding is required.") from error
            raise HTTPException(503, "Sign-in succeeded, but the company workspace could not be loaded.") from error
    if not isinstance(profile, dict) or profile.get("user_id") != user:
        raise HTTPException(503, "The verified company account could not be loaded.")
    return {**profile, "real_data_enabled": real_data_enabled()}


def company_scope(authorization: str | None = Header(default=None),
                  organization: UUID | None = Header(default=None, alias="X-FinX-Organization")):
    if not real_data_enabled():
        raise HTTPException(403, "Company mode is disabled pending staging isolation verification.")
    user = authenticated_user_id(authorization)
    if organization is None:
        raise HTTPException(403, "Select an authorized organization.")
    with user_storage(authorization.split(None, 1)[1].strip()) as db:
        org = str(organization)
        memberships = execute_transaction_query(db.table("organization_memberships").select("role")
                                               .eq("organization_id", org).eq("user_id", user).limit(1))
        if not memberships:
            raise HTTPException(403, "The organization is outside your authorized scope.")
        yield CompanyScope(db, org, user, memberships[0]["role"])


class CompanyTransaction(TransactionCreate):
    department_id: UUID | None = None
    vendor: str | None = Field(default=None, max_length=160)


class BudgetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    month: str = Field(pattern=MONTH_PATTERN)
    department_id: UUID | None = None
    allocated_budget: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class CsvInput(BaseModel):
    content: str = Field(min_length=1, max_length=300_000)
    confirmation: str | None = None


class AnalystInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    month: str = Field(pattern=MONTH_PATTERN)
    message: str = Field(min_length=1, max_length=2000)
    history: History = Field(default_factory=list)
    allow_external: bool = False


def period(scope, month):
    start, end = month_bounds(month)
    return scope.records(start, end)


def department_check(value, departments):
    if value is not None and str(value) not in departments:
        raise HTTPException(422, "Department is outside the selected organization.")


def visible_record(row, scope, departments):
    return {**{key: value for key, value in row.items() if key not in {"user_id", "organization_id", "import_key"}},
            "department": departments.get(row.get("department_id"), "Unassigned"),
            "editable": row.get("user_id") == scope.user}


@router.get("/config")
def config(scope: CompanyScope = Depends(company_scope)):
    return {"mode": "company", "role": scope.role,
            "departments": [{"id": key, "name": name} for key, name in scope.departments().items()]}


@router.get("/transactions")
def transactions(month: str = Query(pattern=MONTH_PATTERN), scope: CompanyScope = Depends(company_scope)):
    departments = scope.departments()
    return {"transactions": [visible_record(row, scope, departments) for row in period(scope, month)]}


def save_transaction(scope, value, transaction_id=None):
    departments = scope.departments()
    department_check(value.department_id, departments)
    payload = value.model_dump(mode="json")
    table = scope.db.table("transactions")
    if transaction_id is None:
        query = table.insert({**payload, "organization_id": scope.organization, "user_id": scope.user})
    else:
        query = (table.update(payload).eq("organization_id", scope.organization)
                 .eq("user_id", scope.user).eq("id", str(transaction_id)))
    rows = execute_transaction_query(query)
    if not rows:
        raise HTTPException(404, "Transaction not found.")
    return visible_record(rows[0], scope, departments)


@router.post("/transactions", status_code=201)
def create_transaction(value: CompanyTransaction, scope: CompanyScope = Depends(company_scope)):
    return save_transaction(scope, value)


@router.put("/transactions/{transaction_id}")
def edit_transaction(transaction_id: UUID, value: CompanyTransaction, scope: CompanyScope = Depends(company_scope)):
    return save_transaction(scope, value, transaction_id)


@router.delete("/transactions/{transaction_id}", status_code=204)
def remove_transaction(transaction_id: UUID, scope: CompanyScope = Depends(company_scope)):
    query = (scope.db.table("transactions").delete().eq("organization_id", scope.organization)
             .eq("user_id", scope.user).eq("id", str(transaction_id)))
    if not execute_transaction_query(query):
        raise HTTPException(404, "Transaction not found.")
    return Response(status_code=204)


def budget_rows(scope, month, transactions):
    start, _ = month_bounds(month)
    departments = scope.departments()
    company = scope.rows("company_budgets", "allocated_budget", month=start.isoformat())
    department = scope.rows("department_budgets", "department_id,allocated_budget", month=start.isoformat())
    allocations = {row["department_id"]: row["allocated_budget"] for row in department}
    totals = {}
    for row in transactions:
        if row["type"] == "expense":
            key = row.get("department_id")
            totals[key] = totals.get(key, Decimal(0)) + to_money(row["amount"])
    def entry(key, name, allocation, spent):
        budget = to_money(allocation) if allocation is not None else None
        status = ("No allocation" if budget is None else "Exceeded" if spent > budget
                  else "Watch" if budget > 0 and spent >= budget * Decimal("0.8") else "On track")
        return {"department_id": key, "department": name, "allocated_budget_inr": budget,
                "actual_expenses_inr": spent, "status": status,
                "remaining_inr": None if budget is None else budget - spent}
    return [entry(None, "Company", company[0]["allocated_budget"] if company else None, sum(totals.values(), Decimal(0))),
            *(entry(key, name, allocations.get(key), totals.get(key, Decimal(0))) for key, name in departments.items())]


@router.get("/overview")
def overview(month: str = Query(pattern=MONTH_PATTERN), scope: CompanyScope = Depends(company_scope)):
    records = period(scope, month)
    return {"mode": "company", "summary": summarize(records), "budgets": budget_rows(scope, month, records)}


@router.put("/budgets")
def put_budget(value: BudgetInput, scope: CompanyScope = Depends(company_scope)):
    if scope.role not in {"manager", "owner"}:
        raise HTTPException(403, "A company manager must update budget allocations.")
    department_check(value.department_id, scope.departments())
    start, _ = month_bounds(value.month)
    payload = {"organization_id": scope.organization, "month": start.isoformat(),
               "allocated_budget": str(value.allocated_budget)}
    table, columns = "company_budgets", "organization_id,month"
    if value.department_id:
        table, columns = "department_budgets", "organization_id,department_id,month"
        payload["department_id"] = str(value.department_id)
    return execute_transaction_query(scope.db.table(table).upsert(payload, on_conflict=columns))[0]


def fingerprint(row):
    parts = [str(row.get(key) or "").strip().casefold() for key in
             ("transaction_date", "type", "department_id", "category", "description", "vendor")]
    parts.append(str(to_money(row["amount"])))
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


@router.get("/import/template")
def import_template():
    return Response(",".join(COLUMNS) + "\n", media_type="text/csv",
                    headers={"Content-Disposition": "attachment; filename=finx-transactions.csv"})


def prepare_import(content, scope):
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")), strict=True)
    departments = scope.departments()
    by_name = {name.casefold(): key for key, name in departments.items()}
    try:
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise HTTPException(422, "Use the exact columns from the FinX CSV template.")
        rows = []
        for index, row in enumerate(reader, 1):
            if index > 500:
                raise HTTPException(422, "At most 500 transactions per import.")
            rows.append(row)
    except csv.Error as error:
        raise HTTPException(422, "Invalid CSV quoting or record format.") from error
    preview, ready = [], []
    existing = {}
    for index, row in enumerate(rows, 2):
        try:
            if None in row or any(value is None for value in row.values()):
                raise ValueError("Missing or extra cells.")
            name = row["department"].strip()
            if name and name.casefold() not in by_name:
                raise ValueError("Unknown department.")
            fields = {key: row[key].strip() for key in ("transaction_date", "type", "amount", "category", "description", "vendor")}
            value = CompanyTransaction(**fields, department_id=by_name.get(name.casefold()))
            payload = value.model_dump(mode="json")
            month = value.transaction_date.isoformat()[:7]
            if month not in existing:
                existing[month] = {fingerprint(item) for item in period(scope, month)}
            key = fingerprint(payload)
            status = "duplicate" if key in existing[month] else "ready"
            if status == "ready":
                existing[month].add(key)
                ready.append({**payload, "organization_id": scope.organization, "user_id": scope.user, "import_key": key})
            preview.append({"row": index, "status": status, **fields, "department": name})
        except ValidationError as error:
            preview.append({"row": index, "status": "invalid",
                            "error": "; ".join(".".join(map(str, item["loc"])) + ": " + item["msg"]
                                               for item in error.errors(include_input=False))})
        except ValueError as error:
            preview.append({"row": index, "status": "invalid", "error": str(error)})
    return preview, ready


@router.post("/import/preview")
def preview_import(value: CsvInput, scope: CompanyScope = Depends(company_scope)):
    preview, ready = prepare_import(value.content, scope)
    digest = hashlib.sha256((scope.organization + scope.user + value.content).encode()).hexdigest()
    return {"rows": preview, "ready": len(ready), "confirmation": digest}


@router.post("/import/confirm")
def confirm_import(value: CsvInput, scope: CompanyScope = Depends(company_scope)):
    digest = hashlib.sha256((scope.organization + scope.user + value.content).encode()).hexdigest()
    if value.confirmation != digest:
        raise HTTPException(409, "Preview this CSV before confirming it.")
    review, ready = prepare_import(value.content, scope)
    if any(row["status"] == "invalid" for row in review):
        raise HTTPException(422, "Correct invalid rows before confirming.")
    inserted = execute_transaction_query(scope.db.table("transactions").upsert(
        ready, on_conflict="organization_id,import_key", ignore_duplicates=True)) if ready else []
    return {"imported": len(inserted), "duplicates": len(review) - len(inserted)}


@router.get("/report")
def report(month: str = Query(pattern=MONTH_PATTERN), scope: CompanyScope = Depends(company_scope)):
    data = analyze_transactions(period(scope, month), month)
    narrative, status = generate_financial_narrative(data)
    return {**data, "ai_status": status, "ai_explanation": narrative.explanation if narrative else None}


@router.post("/what-if")
def what_if(value: WhatIfRequest, scope: CompanyScope = Depends(company_scope)):
    if not value.month:
        raise HTTPException(422, "Select a reporting month.")
    return project_scenario(value, summarize(period(scope, value.month)))


def ml_records(rows, departments):
    columns = ["date", "transaction_type", "transaction_status", "amount_inr", "category", "department", "vendor"]
    return pd.DataFrame([{"date": row["transaction_date"], "transaction_type": row["type"],
                          "transaction_status": "posted", "amount_inr": float(row["amount"]),
                          "category": row["category"], "vendor": row.get("vendor"),
                          "department": departments.get(row.get("department_id"), "Unassigned")} for row in rows],
                        columns=columns)


@router.post("/analyst")
def analyst(value: AnalystInput, scope: CompanyScope = Depends(company_scope)):
    def fallback():
        return local_analyst(value, scope)

    if not org_allowed(setting, scope.organization, value.allow_external):
        return {**fallback(), "response_mode": "local", "provider_status": "external_not_authorized", "tables": []}

    names = {name: identifier for identifier, name in scope.departments().items()}
    periods = {}
    predictions_by_period = {}

    def cached(month):
        if month not in periods:
            periods[month] = period(scope, month)
        return periods[month]

    def records(month, department):
        rows = cached(month)
        return [row for row in rows if row.get("department_id") == names[department]] if department else rows

    def scoring(month, department):
        key = (month, department)
        if key not in predictions_by_period:
            predictions_by_period[key] = predictions(UUID(names[department]), month, scope)
        return predictions_by_period[key]

    def forecast(month, department):
        result = scoring(month, department)
        if not result.get("forecast"):
            raise HTTPException(422, result.get("forecast_unavailable", result.get("reason", "Forecast unavailable.")))
        return result["forecast"]

    def anomalies(month, department):
        result = scoring(month, department)
        if "anomalies" not in result or result.get("anomalies_unavailable"):
            raise HTTPException(422, result.get("anomalies_unavailable", result.get("reason", "Anomaly review unavailable.")))
        return {"flagged": len(result["anomalies"])}

    tools = FinancialTools(names, records, lambda month: budget_rows(scope, month, cached(month)), forecast, anomalies)
    return {"source": "real", **converse(value.message, value.history, value.month, tools, fallback, setting,
                                        external_allowed=True)}


def local_analyst(value, scope):
    start, end = month_bounds(value.month)
    departments = scope.departments()
    rows = scope.records(start, end)
    allocations = budget_rows(scope, value.month, rows)
    if value.message.strip().rstrip("?.").casefold() in {"budget status", "company budget", "company budget status"}:
        company = allocations[0]
        planned = company["allocated_budget_inr"]
        text = (f"Company budget for {value.month}: no allocation has been entered." if planned is None else
                f"Company budget for {value.month}: INR {planned:,.2f} planned, "
                f"INR {company['actual_expenses_inr']:,.2f} recorded. {company['status']}.")
        return {"status": "ok", "source": "real", "response": text}
    budgets = [{"month": value.month, "department": item["department"], "allocated_budget_inr": item["allocated_budget_inr"]}
               for item in allocations
               if item["department_id"] and item["allocated_budget_inr"] is not None]
    names = tuple(dict.fromkeys([*departments.values(), "Unassigned"]))
    ledger = AuthorizedLedger(ml_records(rows, departments), pd.DataFrame(budgets), "real",
                              start.isoformat(), (end - timedelta(days=1)).isoformat(), names)
    return get_ml_service().analyst().answer(value.message, ledger)


@router.get("/predictions")
def predictions(department_id: UUID, month: str = Query(pattern=MONTH_PATTERN),
                scope: CompanyScope = Depends(company_scope)):
    departments = scope.departments()
    department_check(department_id, departments)
    name = departments[str(department_id)]
    start, end = month_bounds(month)
    today = date.today()
    cutoff = min(today, end - timedelta(days=1))
    if cutoff < start:
        return {"status": "unavailable", "reason": "Future budget period has not started.", "limitation": MODEL_NOTE}
    history_start = min(start, cutoff - timedelta(days=365))
    history = scope.records(history_start, cutoff + timedelta(days=1))
    selected = [row for row in history if row.get("department_id") == str(department_id)]
    frame = ml_records(selected, departments)
    result = {"limitation": MODEL_NOTE, "as_of": cutoff, "forecast": [], "anomalies": [], "budget_prediction": None}
    service = get_ml_service()
    forecast = service.require("expense_forecaster")
    if name not in forecast["departments"]:
        # The fitted one-hot encoder supports unseen department categories.
        forecast = {**forecast, "departments": (*forecast["departments"], name)}
    try:
        result["forecast"] = forecast_department_expenses(forecast, frame, name, cutoff).to_dict("records")
        allocation = next(row["allocated_budget_inr"] for row in budget_rows(scope, month, [])
                          if row["department_id"] == str(department_id))
        if allocation is not None and cutoff < end - timedelta(days=1):
            result["budget_prediction"] = predict_budget(forecast, frame, name, allocation, cutoff)
    except ValueError as error:
        result["forecast_unavailable"] = str(error)
    detector = service.require("anomaly_detector")
    company_history = ml_records(history, departments)
    expenses = company_history.loc[company_history["transaction_type"].eq("expense")].copy()
    if not expenses.empty:
        expenses["date"] = pd.to_datetime(expenses["date"])
    if (expenses.empty or not expenses["date"].lt(pd.Timestamp(start)).any()
            or start.isoformat() <= detector["reference_through"]):
        result["anomalies_unavailable"] = "Anomaly review needs prior company expenses and a period after model training."
    else:
        features = transform_expenses(expenses)
        scoped = expenses["date"].ge(pd.Timestamp(start)) & expenses["department"].eq(name)
        current = features.loc[expenses.index[scoped]]
        if not current.empty:
            scores = -detector["pipeline"].score_samples(current)
            for (index, features_row), score in zip(current.iterrows(), scores):
                review = describe_anomaly(features_row, float(score), detector["risk_thresholds"])
                if review["anomaly_flag"]:
                    result["anomalies"].append({"id": history[index]["id"], "date": history[index]["transaction_date"], **review})
    return result
