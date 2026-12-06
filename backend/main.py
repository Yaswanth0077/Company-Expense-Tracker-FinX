from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from functools import lru_cache
import os
from pathlib import Path
import re
from typing import Literal, Optional
from uuid import UUID

import pandas as pd
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from fastapi.middleware.cors import CORSMiddleware
from postgrest.exceptions import APIError
from pydantic import BaseModel, ConfigDict, Field, field_validator
from supabase import Client, create_client
from supabase_auth.errors import AuthError

from ml_service import get_ml_service
from conversation import History, SENSITIVE_DEMO_TEXT, converse
from financial_tools import demo_tools
from finx_analyst import AuthorizedLedger


BACKEND_DIR = Path(__file__).resolve().parent
load_dotenv(dotenv_path=BACKEND_DIR / ".env")
CENT = Decimal("0.01")
ZERO = Decimal("0.00")
PAGE_SIZE = 1000
MONTH_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
DEMO_MONTH = "2026-11"


def setting(name: str, default: Optional[str] = None) -> Optional[str]:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


class TransactionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["income", "expense"]
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    category: str = Field(default="Uncategorized", min_length=1, max_length=80)
    description: Optional[str] = Field(default=None, max_length=500)
    transaction_date: date = Field(default_factory=date.today)


class TransactionOut(TransactionCreate):
    id: str
    created_at: Optional[str] = None
    user_id: Optional[str] = Field(default=None, exclude=True)


class DashboardOut(BaseModel):
    total_income: Decimal
    total_expenses: Decimal
    net_profit: Decimal
    profit_margin: Decimal


class BudgetComparisonRequest(BaseModel):
    month: str = Field(pattern=MONTH_PATTERN)
    income_budget: Decimal = Field(ge=0, max_digits=12, decimal_places=2)
    expense_budget: Decimal = Field(ge=0, max_digits=12, decimal_places=2)


class CategoryBudgetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    month: str = Field(pattern=MONTH_PATTERN)
    category: str = Field(min_length=1, max_length=80)
    budget_amount: Decimal = Field(ge=0, max_digits=12, decimal_places=2)

    @field_validator("category")
    @classmethod
    def normalize_category(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Category must not be blank.")
        return normalized


class GeneratedInsight(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Optional[str] = None
    observation: str = Field(min_length=8, max_length=400)
    recommendation: str = Field(min_length=8, max_length=400)


class FinancialNarrative(BaseModel):
    model_config = ConfigDict(extra="forbid")

    explanation: str = Field(min_length=8, max_length=600)
    insights: list[GeneratedInsight] = Field(min_length=3, max_length=5)


class CategoryRequest(BaseModel):
    type: Literal["income", "expense"]
    description: str = Field(min_length=1, max_length=500)


class CategoryResponse(BaseModel):
    category: Literal[
        "salary",
        "sales",
        "services",
        "investments",
        "refunds",
        "other_income",
        "housing",
        "utilities",
        "food",
        "transportation",
        "healthcare",
        "software",
        "payroll",
        "marketing",
        "supplies",
        "taxes",
        "travel",
        "entertainment",
        "other_expense",
    ]
    corporate_category: Optional[str] = None
    confidence: Optional[float] = None
    manual_review: bool = False


class AssistantRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    data_mode: Literal["demo", "real"]
    month: Optional[str] = Field(default=None, pattern=MONTH_PATTERN)
    conversational: bool = False
    history: History = Field(default_factory=list)


class WhatIfRequest(BaseModel):
    month: Optional[str] = Field(default=None, pattern=MONTH_PATTERN)
    income_change_percent: Decimal = Field(
        default=Decimal("0"), ge=Decimal("-100"), le=Decimal("1000")
    )
    expense_change_percent: Decimal = Field(
        default=Decimal("0"), ge=Decimal("-100"), le=Decimal("1000")
    )
    extra_expense: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)
    hiring_cost: Decimal = Field(default=ZERO, ge=0, max_digits=12, decimal_places=2)


class WhatIfOut(BaseModel):
    baseline_income: Decimal
    baseline_expenses: Decimal
    baseline_profit: Decimal
    projected_income: Decimal
    projected_expenses: Decimal
    extra_expense: Decimal
    hiring_cost: Decimal
    projected_profit: Decimal
    projected_profit_margin: Decimal
    explanation: Optional[str] = None
    explanation_status: Literal["available", "llm_unavailable", "llm_error"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_ml_service()
    yield


app = FastAPI(title="FinX API", lifespan=lifespan)
origins = setting("FRONTEND_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
print("CORS allowed origins:", [origin.strip() for origin in origins.split(",") if origin.strip()])


@lru_cache
def get_supabase() -> Client:
    url = setting("SUPABASE_URL")
    key = setting("SUPABASE_SERVICE_KEY")
    if not url or not key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase is not configured in backend/.env.",
        )
    return create_client(url, key)


def authenticated_user_id(authorization: Optional[str]) -> str:
    scheme, separator, token = (authorization or "").partition(" ")
    if not separator or scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to use real transaction data.",
        )
    try:
        user_response = get_supabase().auth.get_user(token.strip())
    except AuthError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The Supabase access token is invalid or expired.",
        ) from error
    if not user_response or not user_response.user or not user_response.user.id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="The Supabase access token is invalid or expired.",
        )
    return str(user_response.user.id)


def real_data_enabled() -> bool:
    # Enable only after applying the migration and running live tenant checks.
    return os.environ.get("FINX_REAL_DATA_ENABLED", "").casefold() == "true"


def require_org(authorization: Optional[str] = Header(default=None),
                organization: Optional[UUID] = Header(default=None, alias="X-FinX-Organization")) -> str:
    user_id = authenticated_user_id(authorization)
    if not real_data_enabled():
        raise HTTPException(403, "Real-data mode is disabled pending tenant isolation verification.")
    if organization is None:
        raise HTTPException(403, "An authorized organization is required.")
    matches = execute_transaction_query(
        get_supabase().table("organization_memberships").select("organization_id")
        .eq("user_id", user_id).eq("organization_id", str(organization)).limit(1)
    )
    if not matches:
        raise HTTPException(403, "The organization is outside your authorized scope.")
    return str(organization)


@app.get("/api/session")
def session_info(authorization: Optional[str] = Header(default=None)):
    user_id = authenticated_user_id(authorization)
    return {"user_id": user_id, "real_data_enabled": real_data_enabled()}


def month_bounds(month: str) -> tuple[date, date]:
    year, month_number = (int(part) for part in month.split("-"))
    try:
        start = date(year, month_number, 1)
    except ValueError as error:
        raise HTTPException(422, "Month is outside the supported range.") from error
    if year == 9999 and month_number == 12:
        raise HTTPException(422, "Month is outside the supported range.")
    if month_number == 12:
        end = date(year + 1, 1, 1)
    else:
        end = date(year, month_number + 1, 1)
    return start, end


def transaction_query(user_id: str, month: Optional[str] = None, organization: Optional[str] = None):
    query = get_supabase().table("transactions").select("*").eq("user_id", user_id)
    if organization is not None:
        query = query.eq("organization_id", organization)
    if month:
        start, end = month_bounds(month)
        query = query.gte("transaction_date", start.isoformat()).lt("transaction_date", end.isoformat())
    return query.order("transaction_date", desc=True).order("id", desc=True)


def execute_transaction_query(query):
    try:
        return query.execute().data or []
    except APIError as error:
        raise HTTPException(503, "Authenticated transaction storage is unavailable.") from error


def fetch_user_transactions(user_id: str, month: Optional[str] = None, organization: Optional[str] = None) -> list[dict]:
    query = transaction_query(user_id, month, organization)
    records = []
    offset = 0
    while True:
        page = execute_transaction_query(query.range(offset, offset + PAGE_SIZE - 1))
        records.extend(page)
        if len(page) < PAGE_SIZE:
            return records
        offset += PAGE_SIZE


def owned_records(authorization: Optional[str], month: Optional[str], organization: str) -> list[dict]:
    return fetch_user_transactions(authenticated_user_id(authorization), month, organization)


def to_money(value: object) -> Decimal:
    if value is None:
        return ZERO
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def summarize(records: list[dict]) -> DashboardOut:
    income = sum(
        (to_money(row.get("amount")) for row in records if row.get("type") == "income"),
        ZERO,
    )
    expenses = sum(
        (to_money(row.get("amount")) for row in records if row.get("type") == "expense"),
        ZERO,
    )
    profit = income - expenses
    margin = (profit / income * Decimal("100")) if income else ZERO
    return DashboardOut(
        total_income=income.quantize(CENT, rounding=ROUND_HALF_UP),
        total_expenses=expenses.quantize(CENT, rounding=ROUND_HALF_UP),
        net_profit=profit.quantize(CENT, rounding=ROUND_HALF_UP),
        profit_margin=margin.quantize(CENT, rounding=ROUND_HALF_UP),
    )


def analyze_transactions(records: list[dict], month: str) -> dict:
    summary = summarize(records)
    category_totals: dict[str, Decimal] = {}
    category_counts: dict[str, int] = {}
    for row in records:
        if row.get("type") != "expense":
            continue
        category = str(row.get("category") or "Uncategorized").strip()
        category_totals[category] = category_totals.get(category, ZERO) + to_money(
            row.get("amount")
        )
        category_counts[category] = category_counts.get(category, 0) + 1

    breakdown = [
        {
            "category": category,
            "amount": amount.quantize(CENT, rounding=ROUND_HALF_UP),
            "percent_of_expenses": (
                (amount / summary.total_expenses * Decimal("100")).quantize(
                    CENT, rounding=ROUND_HALF_UP
                )
                if summary.total_expenses
                else ZERO
            ),
            "transaction_count": category_counts[category],
        }
        for category, amount in sorted(
            category_totals.items(), key=lambda item: item[1], reverse=True
        )
    ]
    return {
        "month": month,
        "total_income": summary.total_income,
        "total_expenses": summary.total_expenses,
        "net_profit": summary.net_profit,
        "profit_margin": summary.profit_margin,
        "transaction_count": len(records),
        "category_breakdown": breakdown,
        "top_spending_categories": breakdown[:3],
    }


DEMO_TRANSACTION_ROWS = (
    (1, "income", "sales", "November client invoice", "4300.00"),
    (1, "expense", "housing", "Studio rent", "1125.00"),
    (2, "expense", "utilities", "Electricity and internet", "145.00"),
    (3, "expense", "software", "Design software subscription", "49.00"),
    (3, "expense", "food", "Team lunch", "36.00"),
    (4, "expense", "marketing", "Search campaign", "220.00"),
    (5, "expense", "transportation", "Local delivery and transit", "28.00"),
    (6, "expense", "supplies", "Packaging supplies", "164.00"),
    (7, "income", "services", "Consulting project payment", "1850.00"),
    (7, "expense", "payroll", "Part-time payroll", "950.00"),
    (8, "expense", "food", "Client meeting refreshments", "74.00"),
    (9, "expense", "healthcare", "First-aid and health supplies", "65.00"),
    (10, "expense", "software", "Cloud hosting", "120.00"),
    (11, "expense", "travel", "Regional client visit", "280.00"),
    (12, "expense", "taxes", "Sales tax payment", "310.00"),
    (13, "income", "sales", "Online store payout", "2740.00"),
    (14, "expense", "supplies", "Printer and stationery", "86.00"),
    (15, "expense", "food", "Team groceries", "42.00"),
    (16, "expense", "utilities", "Water and electricity", "158.00"),
    (17, "expense", "marketing", "Newsletter placement", "340.00"),
    (18, "expense", "transportation", "Fuel and parking", "31.00"),
    (19, "expense", "entertainment", "Customer event tickets", "55.00"),
    (20, "expense", "payroll", "Part-time payroll", "950.00"),
    (21, "expense", "food", "Team lunch", "91.00"),
    (22, "income", "services", "Website maintenance contract", "1275.00"),
    (23, "expense", "software", "Project management tool", "45.00"),
    (23, "expense", "other_expense", "Equipment repair", "180.00"),
    (24, "expense", "travel", "Client-site train fare", "190.00"),
    (25, "expense", "supplies", "Shipping materials", "68.00"),
    (26, "expense", "healthcare", "Workplace first-aid refill", "42.00"),
    (27, "expense", "food", "Team coffee and snacks", "38.00"),
    (28, "expense", "taxes", "Quarterly tax installment", "180.00"),
    (29, "expense", "transportation", "Delivery fuel", "27.00"),
    (29, "expense", "entertainment", "Customer appreciation", "48.00"),
    (30, "income", "sales", "Online store payout", "3260.00"),
    (30, "expense", "utilities", "Mobile and internet", "152.00"),
)


def generate_demo_transactions() -> list[dict]:
    return [
        {
            "id": f"demo-{index:03d}",
            "type": transaction_type,
            "amount": amount,
            "category": category,
            "description": description,
            "transaction_date": date(2026, 11, day).isoformat(),
        }
        for index, (day, transaction_type, category, description, amount)
        in enumerate(DEMO_TRANSACTION_ROWS, start=1)
    ]



def generate_financial_narrative(analysis: dict) -> tuple[Optional[FinancialNarrative], str]:
    if not analysis["transaction_count"]:
        return None, "no_data"
    net_profit, income, expenses = (
        analysis["net_profit"], analysis["total_income"], analysis["total_expenses"]
    )
    insights = [
        GeneratedInsight(
            observation=f"Posted income of {income:,.2f} and expenses of {expenses:,.2f} produced a net result of {net_profit:,.2f}.",
            recommendation="Compare the net result with the prior period and approved operating plan.",
        ),
        GeneratedInsight(
            observation=f"Recorded transactions in this report: {analysis['transaction_count']}.",
            recommendation="Reconcile posted records against the statement before using these totals.",
        ),
        GeneratedInsight(
            observation=(f"The calculated profit margin was {analysis['profit_margin']:.2f}%." if income
                         else "A profit margin is unavailable because no income was recorded."),
            recommendation="Check recurring expenses and revenue changes before committing additional spending.",
        ),
    ]
    for row in analysis["top_spending_categories"][:2]:
        insights.append(GeneratedInsight(
            category=row["category"],
            observation=f"This category accounted for {row['percent_of_expenses']:.2f}% of posted expenses.",
            recommendation="Review its largest invoices and upcoming commitments.",
        ))
    direction = "above" if net_profit > ZERO else "below" if net_profit < ZERO else "equal to"
    explanation = f"Posted income was {direction} posted expenses. Net result: {net_profit:,.2f}."
    return FinancialNarrative(explanation=explanation, insights=insights), "available"


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/ready")
def readiness() -> dict[str, str]:
    if not get_ml_service().demo_ready():
        raise HTTPException(503, "Demo artifacts, evaluation reports or the verified demo ledger are unavailable.")
    return {"status": "ready"}


@app.post(
    "/api/transactions",
    response_model=TransactionOut,
    status_code=status.HTTP_201_CREATED,
)
def add_transaction(
    transaction: TransactionCreate,
    authorization: Optional[str] = Header(default=None),
    organization: str = Depends(require_org),
) -> dict:
    payload = transaction.model_dump(mode="json")
    payload["amount"] = str(transaction.amount.quantize(CENT))
    payload["user_id"] = authenticated_user_id(authorization)
    if organization is not None:
        payload["organization_id"] = organization
    rows = execute_transaction_query(get_supabase().table("transactions").insert(payload))
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Supabase did not return the created transaction.",
        )
    return rows[0]


@app.get("/api/transactions", response_model=list[TransactionOut])
def list_transactions(
    transaction_type: Optional[Literal["income", "expense"]] = Query(
        default=None, alias="type"
    ),
    month: Optional[str] = Query(default=None, pattern=MONTH_PATTERN),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    authorization: Optional[str] = Header(default=None),
    organization: str = Depends(require_org),
) -> list[dict]:
    query = transaction_query(authenticated_user_id(authorization), month, organization)
    if transaction_type:
        query = query.eq("type", transaction_type)
    return execute_transaction_query(query.range(offset, offset + limit - 1))


@app.put("/api/transactions/{transaction_id}", response_model=TransactionOut)
def update_transaction(transaction_id: UUID, transaction: TransactionCreate,
                       authorization: Optional[str] = Header(default=None),
                       organization: str = Depends(require_org)):
    payload = transaction.model_dump(mode="json")
    query = (get_supabase().table("transactions").update(payload)
             .eq("id", str(transaction_id)).eq("user_id", authenticated_user_id(authorization)))
    rows = execute_transaction_query(query.eq("organization_id", organization))
    if not rows:
        raise HTTPException(404, "Transaction not found.")
    return rows[0]


@app.delete("/api/transactions/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_transaction(transaction_id: UUID, authorization: Optional[str] = Header(default=None),
                       organization: str = Depends(require_org)) -> Response:
    user_id = authenticated_user_id(authorization)
    query = get_supabase().table("transactions").delete().eq("id", str(transaction_id)).eq("user_id", user_id)
    if organization is not None:
        query = query.eq("organization_id", organization)
    if not execute_transaction_query(query):
        raise HTTPException(404, "Transaction not found.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/api/dashboard", response_model=DashboardOut)
def dashboard(month: Optional[str] = Query(default=None, pattern=MONTH_PATTERN),
              authorization: Optional[str] = Header(default=None),
              organization: str = Depends(require_org)):
    return summarize(owned_records(authorization, month, organization))


@app.post("/api/budgets/compare")
def compare_budget(request: BudgetComparisonRequest, authorization: Optional[str] = Header(default=None),
                   organization: str = Depends(require_org)) -> dict:
    summary = summarize(owned_records(authorization, request.month, organization))
    income_budget = request.income_budget.quantize(CENT)
    expense_budget = request.expense_budget.quantize(CENT)
    return {
        "month": request.month,
        "income": {
            "budget": income_budget,
            "actual": summary.total_income,
            "remaining": (income_budget - summary.total_income).quantize(CENT),
        },
        "expenses": {
            "budget": expense_budget,
            "actual": summary.total_expenses,
            "remaining": (expense_budget - summary.total_expenses).quantize(CENT),
        },
        "net_profit": summary.net_profit,
        "profit_margin": summary.profit_margin,
    }


@app.get("/api/insights")
def financial_insights(month: str = Query(pattern=MONTH_PATTERN),
                          authorization: Optional[str] = Header(default=None),
                          organization: str = Depends(require_org)) -> dict:
    analysis = analyze_transactions(owned_records(authorization, month, organization), month)
    narrative, ai_status = generate_financial_narrative(analysis)
    return {
        **analysis,
        "insights": narrative.insights if narrative else [],
        "ai_status": ai_status,
    }


@app.get("/api/reports/monthly")
def monthly_financial_report(month: str = Query(pattern=MONTH_PATTERN),
                          authorization: Optional[str] = Header(default=None),
                          organization: str = Depends(require_org)) -> dict:
    analysis = analyze_transactions(owned_records(authorization, month, organization), month)
    narrative, ai_status = generate_financial_narrative(analysis)
    return {
        "month": month,
        "summary": {
            "total_income": analysis["total_income"],
            "total_expenses": analysis["total_expenses"],
            "net_profit": analysis["net_profit"],
            "profit_margin": analysis["profit_margin"],
            "transaction_count": analysis["transaction_count"],
        },
        "category_breakdown": analysis["category_breakdown"],
        "ai_explanation": narrative.explanation if narrative else None,
        "insights": narrative.insights if narrative else [],
        "recommendations": (
            [insight.recommendation for insight in narrative.insights]
            if narrative
            else []
        ),
        "ai_status": ai_status,
    }


def require_department_ownership(authorization: Optional[str]) -> None:
    authenticated_user_id(authorization)
    raise HTTPException(403, "Real department and category budgets require an ownership-aware schema.")


@app.put("/api/budgets/categories")
def save_category_budget(request: CategoryBudgetRequest, authorization: Optional[str] = Header(default=None)):
    require_department_ownership(authorization)


@app.get("/api/budgets/alerts")
def category_budget_alerts(month: str = Query(pattern=MONTH_PATTERN),
                           authorization: Optional[str] = Header(default=None)):
    require_department_ownership(authorization)


EXPENSE_API_CATEGORIES = {
    "Payroll": "payroll",
    "Software and Licenses": "software",
    "Cloud and Infrastructure": "software",
    "Marketing and Advertising": "marketing",
    "Travel and Transportation": "transportation",
    "Office Supplies": "supplies",
    "Rent and Utilities": "utilities",
    "Professional Services": "other_expense",
    "Training and Development": "other_expense",
    "Equipment and Hardware": "other_expense",
    "Employee Benefits": "other_expense",
    "Miscellaneous": "other_expense",
}


@app.post("/api/ai/categorize", response_model=CategoryResponse, response_model_exclude_none=True)
def categorize_transaction(request: CategoryRequest):
    if not request.description.strip():
        raise HTTPException(422, "Description must not be blank.")
    if request.type == "income":
        matches = [
            category for category, pattern in (
                ("refunds", r"\b(?:refund|rebate)\b"), ("salary", r"\b(?:salary|wages)\b"),
                ("investments", r"\b(?:dividend|interest income)\b"),
                ("services", r"\b(?:consulting|services?|retainer)\b"),
                ("sales", r"\b(?:sales|product sale)\b"),
            ) if re.search(pattern, request.description, flags=re.I)
        ]
        return CategoryResponse(category=matches[0] if len(matches) == 1 else "other_income",
                                manual_review=len(matches) != 1)
    result = get_ml_service().classify_expense(request.description)
    label = result["category"]
    category = EXPENSE_API_CATEGORIES.get(label, "other_expense")
    return CategoryResponse(category=category, corporate_category=label if label in EXPENSE_API_CATEGORIES else None,
                            confidence=result["confidence"], manual_review=result["manual_review"])


@app.post("/api/ai/assistant")
def financial_assistant(
    request: AssistantRequest,
    authorization: Optional[str] = Header(default=None),
    organization: Optional[UUID] = Header(default=None, alias="X-FinX-Organization"),
) -> dict[str, str]:
    result = chat(
        ChatRequest(message=request.question, data_mode="real"),
        authorization, organization,
    )
    return {"answer": result["answer"]}


CHAT_SUGGESTIONS = {
    "where am i spending the most?": "financial_recommendations",
    "how much did i earn after expenses?": "operating_surplus",
    "what are my largest expense categories?": "category_breakdown",
}


def real_chat_ledger(records, start, cutoff):
    rows = [{"date": row["transaction_date"], "department": "Personal ledger",
             "category": row["category"], "amount_inr": row["amount"], "transaction_type": row["type"],
             "transaction_status": "posted"} for row in records]
    return AuthorizedLedger(pd.DataFrame(rows), pd.DataFrame(), "real", start, cutoff, ("Personal ledger",))


@app.post("/api/chat")
def chat(request: ChatRequest, authorization: Optional[str] = Header(default=None),
         organization: Optional[UUID] = Header(default=None, alias="X-FinX-Organization")) -> dict:
    if request.data_mode == "demo":
        month = request.month or DEMO_MONTH
        start, end = month_bounds(month)
        service = get_ml_service()
        demo = service.demo_ledger()
        cutoff = min(pd.Timestamp(end - timedelta(days=1)), demo.as_of)
        if cutoff < pd.Timestamp(start) or pd.Timestamp(start) < demo.coverage_start:
            raise HTTPException(422, "The selected month is outside the synthetic demo ledger.")
        ledger = AuthorizedLedger(demo.records, demo.budgets, "demo", demo.coverage_start, cutoff, demo.departments)
        rows = ledger.records.loc[ledger.records["date"].ge(pd.Timestamp(start))
                                  & ledger.records["transaction_status"].eq("posted")]
        records = rows.rename(columns={"amount_inr": "amount", "transaction_type": "type"}).to_dict("records")
        data_source = "Synthetic FinX corporate transactions"
    else:
        scope = require_org(authorization, organization)
        user_id = authenticated_user_id(authorization)
        month = request.month or date.today().strftime("%Y-%m")
        start, end = month_bounds(month)
        cutoff = min(end - timedelta(days=1), date.today())
        if cutoff < start:
            raise HTTPException(422, "The requested month is in the future.")
        records = [row for row in fetch_user_transactions(user_id, month, scope)
                   if start <= date.fromisoformat(str(row["transaction_date"])) <= cutoff]
        data_source = "Your authenticated Supabase transactions"
        if records:
            ledger = real_chat_ledger(records, start, cutoff)

    analysis = analyze_transactions(records, month)
    summary = {"total_income": analysis["total_income"], "total_expenses": analysis["total_expenses"],
               "net_savings": analysis["net_profit"], "profit_margin": analysis["profit_margin"],
               "transaction_count": analysis["transaction_count"]}
    def fallback():
        if not records:
            return {"response": "No transactions were found in the selected ledger for this month."}
        confirmed = CHAT_SUGGESTIONS.get(request.message.strip().casefold())
        analyst = get_ml_service().analyst(corporate_demo=request.data_mode == "demo")
        return analyst.answer(request.message, ledger, confirmed_intent=confirmed)

    response = (converse(request.message, request.history, month, demo_tools(service, demo, month), fallback, setting,
                         external_allowed=not SENSITIVE_DEMO_TEXT.search(request.message))
                if request.conversational and request.data_mode == "demo"
                else {**fallback(), "response_mode": "local", "tables": []})
    return {"data_mode": request.data_mode, "month": month, "data_source": data_source, **response,
            "answer": response["response"],
            "summary": summary, "category_breakdown": analysis["category_breakdown"]}


@app.post("/api/what-if", response_model=WhatIfOut)
def simulate_what_if(request: WhatIfRequest, authorization: Optional[str] = Header(default=None),
                     organization: str = Depends(require_org)) -> WhatIfOut:
    return project_scenario(request, summarize(owned_records(authorization, request.month, organization)))


def project_scenario(request: WhatIfRequest, baseline: DashboardOut) -> WhatIfOut:
    factor = Decimal("100")
    projected_income = (
        baseline.total_income
        * (Decimal("1") + request.income_change_percent / factor)
    ).quantize(CENT, rounding=ROUND_HALF_UP)
    projected_expenses = (
        baseline.total_expenses
        * (Decimal("1") + request.expense_change_percent / factor)
    ).quantize(CENT, rounding=ROUND_HALF_UP) + request.extra_expense + request.hiring_cost
    projected_expenses = projected_expenses.quantize(CENT, rounding=ROUND_HALF_UP)
    projected_profit = projected_income - projected_expenses
    projected_margin = (
        projected_profit / projected_income * factor if projected_income else ZERO
    ).quantize(CENT, rounding=ROUND_HALF_UP)

    difference = projected_profit - baseline.net_profit
    explanation = (
        f"Applying the supplied scenario changes the net result by {difference:,.2f}. "
        f"Projected income is {projected_income:,.2f} and projected expenses are {projected_expenses:,.2f}, "
        f"including {request.extra_expense + request.hiring_cost:,.2f} in specified additional costs."
    )

    return WhatIfOut(
        baseline_income=baseline.total_income,
        baseline_expenses=baseline.total_expenses,
        baseline_profit=baseline.net_profit,
        projected_income=projected_income,
        projected_expenses=projected_expenses,
        extra_expense=request.extra_expense.quantize(CENT),
        hiring_cost=request.hiring_cost.quantize(CENT),
        projected_profit=projected_profit,
        projected_profit_margin=projected_margin,
        explanation=explanation,
        explanation_status="available",
    )


def demo_scope(data_mode: Literal["demo", "real"], department: str, as_of: date,
               authorization: Optional[str]):
    if data_mode == "real":
        require_department_ownership(authorization)
    service = get_ml_service()
    ledger = service.demo_ledger()
    if department not in ledger.departments:
        raise HTTPException(422, "Choose a department in the synthetic demo ledger.")
    if not ledger.coverage_start.date() <= as_of <= min(ledger.as_of, service.demo.as_of).date():
        raise HTTPException(422, "The cutoff is outside synthetic ledger coverage.")
    return service


@app.get("/api/ml/anomalies")
def detect_anomalies(department: str = Query(min_length=1, max_length=80),
                     month: str = Query(pattern=MONTH_PATTERN), limit: int = Query(default=25, ge=1, le=100),
                     data_mode: Literal["demo", "real"] = "demo",
                     authorization: Optional[str] = Header(default=None)):
    start, end = month_bounds(month)
    end -= timedelta(days=1)
    service = demo_scope(data_mode, department, end, authorization)
    return {"data_mode": "demo", "department": department, "month": month,
            **service.demo_anomalies(department, pd.Timestamp(start), pd.Timestamp(end), limit)}


@app.get("/api/ml/forecasts")
def expense_forecast(as_of: date, department: str = Query(min_length=1, max_length=80),
                     data_mode: Literal["demo", "real"] = "demo",
                     authorization: Optional[str] = Header(default=None)):
    service = demo_scope(data_mode, department, as_of, authorization)
    try:
        rows = service.demo_forecast(department, as_of)
    except ValueError as error:
        raise HTTPException(422, "The supplied history does not support four future weeks at this cutoff.") from error
    return {"data_mode": "demo", "department": department, "as_of": as_of, "forecasts": rows}


@app.get("/api/demo/forecast-dashboard")
def forecast_dashboard(as_of: date, department: str = "company", narrative: bool = False):
    from forecast_dashboard import dashboard, interpret
    service = get_ml_service()
    ledger = service.demo_ledger()
    demo_scope("demo", ledger.departments[0] if department == "company" else department, as_of, None)
    try:
        result = dashboard(service, department, as_of)
    except ValueError as error:
        raise HTTPException(422, "Insufficient point-in-time history. Choose a date on or after model training with enough completed weeks.") from error
    return interpret(result, setting) if narrative else result


@app.get("/api/ml/budget-alerts")
def predictive_budget_alert(as_of: date, department: str = Query(min_length=1, max_length=80),
                            data_mode: Literal["demo", "real"] = "demo",
                            authorization: Optional[str] = Header(default=None)):
    service = demo_scope(data_mode, department, as_of, authorization)
    try:
        projection = service.demo_budget(department, as_of)
    except ValueError as error:
        raise HTTPException(422, "The supplied history does not support a budget projection at this cutoff.") from error
    return {"data_mode": "demo", "as_of": as_of, **projection}


@app.get("/api/ml/performance")
def model_performance():
    return get_ml_service().metrics()


def demo_month(month: str):
    ledger = get_ml_service().demo_ledger()
    start, end = (pd.Timestamp(day) for day in month_bounds(month))
    if start < ledger.coverage_start or start > ledger.as_of:
        raise HTTPException(422, "Choose a month within the synthetic ledger.")
    records = ledger.records.loc[ledger.records["date"].ge(start) & ledger.records["date"].lt(end)]
    return ledger, records


def demo_finance_rows(records):
    return records.loc[records["transaction_status"].eq("posted")].rename(
        columns={"amount_inr": "amount", "transaction_type": "type"}
    ).to_dict("records")


from transaction_entry import EntryText, draft


@app.post("/api/demo/transactions/draft")
def demo_entry(value: EntryText):
    service = get_ml_service()
    return draft(value, service.demo_ledger().departments, service.classify_expense, setting, external=True)


@app.get("/api/demo/config")
def demo_config():
    ledger = get_ml_service().demo_ledger()
    return {"data_mode": "demo", "first_month": ledger.coverage_start.strftime("%Y-%m"),
            "last_month": ledger.as_of.strftime("%Y-%m"), "departments": ledger.departments,
            "categories": {key: sorted(group["category"].unique()) for key, group in get_ml_service().demo.records.groupby("transaction_type")},
            "real_data_enabled": real_data_enabled()}


@app.get("/api/demo/overview")
def demo_overview(month: str = Query(pattern=MONTH_PATTERN)):
    ledger, records = demo_month(month)
    posted = ledger.records.loc[ledger.records["transaction_status"].eq("posted")]
    last = pd.Period(month, freq="M")
    first = max(last - 5, ledger.coverage_start.to_period("M"))
    totals = posted.assign(period=posted["date"].dt.to_period("M")).groupby(
        ["period", "transaction_type"]
    )["amount_inr"].sum()
    history = [{"month": str(period), "income": totals.get((period, "income"), ZERO),
                "expenses": totals.get((period, "expense"), ZERO)}
               for period in pd.period_range(first, last, freq="M")]
    budgets = ledger.budgets.loc[ledger.budgets["month"].eq(month)]
    allocated = budgets["allocated_budget_inr"].sum()
    summary = summarize(demo_finance_rows(records))
    return {"data_mode": "demo", "month": month, "summary": summary, "history": history,
            "allocated_budget_inr": allocated,
            "budget_utilization_pct": to_money(100 * summary.total_expenses / allocated) if allocated else None}


@app.get("/api/demo/transactions")
def demo_transactions(month: str = Query(pattern=MONTH_PATTERN)):
    ledger = get_ml_service().demo_ledger()
    month_bounds(month)
    if month < ledger.coverage_start.strftime("%Y-%m") or month > ledger.as_of.strftime("%Y-%m"):
        return {"data_mode": "demo", "transactions": []}
    _, records = demo_month(month)
    records = records.rename(columns={"transaction_id": "id", "transaction_type": "type", "amount_inr": "amount",
                                       "date": "transaction_date"}).sort_values("transaction_date", ascending=False)
    columns = ["id", "type", "amount", "category", "description", "transaction_date", "department", "transaction_status", "vendor"]
    return {"data_mode": "demo", "transactions": records[columns].to_dict("records")}


@app.get("/api/demo/departments")
def demo_departments(month: str = Query(pattern=MONTH_PATTERN)):
    ledger, records = demo_month(month)
    posted_expenses = records.loc[records["transaction_status"].eq("posted") & records["transaction_type"].eq("expense")]
    actuals = posted_expenses.groupby("department")["amount_inr"].sum()
    budgets = ledger.budgets.loc[ledger.budgets["month"].eq(month)]
    return {"data_mode": "demo", "month": month, "departments": [
        {"department": item.department, "allocated_budget_inr": item.allocated_budget_inr,
         "actual_expenses_inr": actuals.get(item.department, ZERO)}
        for item in budgets.itertuples(index=False)
    ]}


@app.get("/api/demo/report")
def demo_report(month: str = Query(pattern=MONTH_PATTERN), period: Literal["month", "quarter", "year"] = "month"):
    ledger, records = demo_month(month)
    if period != "month":
        window = pd.Period(month, freq="Q" if period == "quarter" else "Y")
        records = ledger.records.loc[ledger.records["date"].between(window.start_time, window.end_time)]

    analysis = analyze_transactions(demo_finance_rows(records), month)
    narrative, narrative_status = generate_financial_narrative(analysis)
    return {"data_mode": "demo", "period": period, **analysis, "ai_status": narrative_status,
            "ai_explanation": narrative.explanation if narrative else None,
            "insights": narrative.insights if narrative else []}


@app.post("/api/demo/what-if")
def demo_what_if(request: WhatIfRequest):
    _, records = demo_month(request.month or DEMO_MONTH)
    return {"data_mode": "demo", **project_scenario(request, summarize(demo_finance_rows(records))).model_dump(mode="json")}


from company import router as company_router

from company import CsvInput, prepare_import


@app.post("/api/demo/transactions/import-preview")
def demo_import_preview(value: CsvInput):
    rows, _ = prepare_import(value.content)
    allowed = demo_config()["categories"]
    for row in rows:
        if row["status"] != "invalid" and (row["category"] not in allowed[row["type"]] or not row["description"].strip()):
            row.update(status="invalid", error="Supply a description and a category for this transaction type.")
    return {"rows": rows}


from demo_session import DemoSessionMiddleware, create_session, mutate


class DemoTransaction(TransactionCreate):
    department: str
    vendor: str = Field(default="", max_length=160)
    transaction_status: Literal["posted", "pending", "voided"] = "posted"


def demo_row(value, baseline):
    if value.department not in baseline.departments or not (value.description or "").strip():
        raise HTTPException(422, "Supply a description and valid demo department.")
    day = pd.Timestamp(value.transaction_date)
    if not baseline.coverage_start <= day <= baseline.as_of + pd.DateOffset(years=5):
        raise HTTPException(422, "Transaction date is outside supported demo dates.")
    if value.category not in set(baseline.records.loc[baseline.records["transaction_type"].eq(value.type), "category"]):
        raise HTTPException(422, "Choose a valid category for the transaction type.")
    return {"date": day, "department": value.department, "transaction_type": value.type,
            "category": value.category, "description": value.description.strip(), "vendor": value.vendor.strip(),
            "amount_inr": to_money(value.amount), "transaction_status": value.transaction_status,
            "payment_method": "Unspecified"}


@app.post("/api/demo/session")
def open_demo_session(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return create_session()


@app.post("/api/demo/transactions", status_code=201)
def add_demo_transaction(value: DemoTransaction):
    baseline = get_ml_service().demo
    return {"id": mutate(baseline, [demo_row(value, baseline)])[0]}


@app.put("/api/demo/transactions/{transaction_id}")
def edit_demo_transaction(transaction_id: str, value: DemoTransaction):
    baseline = get_ml_service().demo
    return {"id": mutate(baseline, [demo_row(value, baseline)], target=transaction_id)[0]}


@app.delete("/api/demo/transactions/{transaction_id}", status_code=204)
def remove_demo_transaction(transaction_id: str):
    mutate(get_ml_service().demo, [], target=transaction_id, delete=True)


@app.post("/api/demo/transactions/import-confirm")
def confirm_demo_import(value: CsvInput):
    review = demo_import_preview(value)["rows"]
    if any(row["status"] == "invalid" for row in review):
        raise HTTPException(422, "Correct invalid CSV rows before importing.")
    baseline = get_ml_service().demo
    fields = ("transaction_date", "type", "amount", "category", "description", "department", "vendor")
    rows = [demo_row(DemoTransaction(**{key: row[key] for key in fields}), baseline)
            for row in review if row["status"] == "ready"]
    inserted = mutate(baseline, rows, deduplicate=True)
    return {"imported": len(inserted), "duplicates": len(review) - len(inserted)}


app.include_router(company_router)
core_app = app

# Wrap the complete ASGI app so unhandled error responses also receive CORS headers.
app = CORSMiddleware(
    app=DemoSessionMiddleware(app),
    allow_origins=[origin.strip() for origin in origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
