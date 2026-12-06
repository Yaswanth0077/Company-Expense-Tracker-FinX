"""Extract reviewable transaction drafts. This module has no storage client."""
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException
from openai import APIError
from pydantic import BaseModel, Field

from conversation import SENSITIVE_DEMO_TEXT, groq_client


class EntryText(BaseModel):
    text: str = Field(min_length=3, max_length=500)
    timezone: str = Field(min_length=1, max_length=100)
    use_groq: bool = True


AMOUNT = re.compile(r"(?:(?:₹|\bINR\s*|\bRs\.?\s*)\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(crores?|lakhs?|k)?\b|\b(\d[\d,]*(?:\.\d{1,2})?)\s*(crores?|lakhs?|k)\b)", re.I)
DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|today|yesterday|tomorrow|(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2},? \d{4})\b", re.I)


def draft(value, departments, classify, setting, *, external):
    try:
        today = datetime.now(ZoneInfo(value.timezone)).date()
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(422, "Choose a valid time zone.")
    text = value.text.strip()
    fields = {"description": text}
    amounts = list(AMOUNT.finditer(text))
    if len(amounts) == 1 and not re.search(r"[-−]\s*$", text[:amounts[0].start()]):
        number, unit, other, suffix = amounts[0].groups()
        amount = Decimal((number or other).replace(",", ""))
        unit = (unit or suffix or "").lower().rstrip("s")
        amount *= {"k": 1000, "lakh": 100000, "crore": 10000000, "": 1}[unit]
        if 0 < amount < 10**10:
            fields["amount"] = str(amount)
    dates = DATE.findall(text)
    if len(dates) == 1:
        token = dates[0].lower()
        try:
            if token in {"today", "tomorrow", "yesterday"}:
                day = today + timedelta(days={"today": 0, "tomorrow": 1, "yesterday": -1}[token])
            elif "-" in token:
                day = date.fromisoformat(token)
            else:
                day = datetime.strptime(token.replace(",", ""), "%B %d %Y").date()
            fields["transaction_date"] = day.isoformat()
        except ValueError:
            pass
    matches = [name for name in departments if re.search(r"\b" + re.escape(name) + r"\b", text, re.I)]
    if len(matches) == 1:
        fields["department"] = matches[0]
    expense = re.search(r"\b(paid|spent|purchased|bought|expense)\b", text, re.I)
    income = re.search(r"\b(received|earned|revenue|income)\b", text, re.I)
    if bool(expense) != bool(income):
        fields["type"] = "expense" if expense else "income"
    provider = "local"
    if external and value.use_groq and not SENSITIVE_DEMO_TEXT.search(text):
        client, model = groq_client(setting)
        if client:
            try:
                reply = client.chat.completions.create(model=model, messages=[
                    {"role":"system","content":"Extract transaction fields as JSON: description, amount (INR numeric string), amount_evidence (exact source phrase), transaction_date (ISO), date_evidence (exact date phrase), type (income or expense), type_evidence (exact source verb), department and category. Use null for missing or ambiguous details. Description must be an exact substring of the input. Today is "+today.isoformat()+". Departments: "+json.dumps(list(departments))},
                    {"role":"user","content":text}], response_format={"type":"json_object"}, max_completion_tokens=400)
                parsed = json.loads(reply.choices[0].message.content or "{}")
                if isinstance(parsed, dict):
                    description = parsed.get("description")
                    if isinstance(description, str) and description.strip() and description in text:
                        fields["description"] = description
                    verb = parsed.get("type_evidence")
                    if not income and not expense and isinstance(verb, str) and verb.casefold() in text.casefold():
                        meaning = {"collected": "income", "sold": "income", "remitted": "expense",
                                   "purchased": "expense", "disbursed": "expense"}.get(verb.casefold())
                        if meaning and meaning == parsed.get("type"):
                            fields["type"] = meaning
                    evidence = parsed.get("amount_evidence")
                    if not amounts and isinstance(evidence, str) and evidence and evidence in text:
                        match = re.fullmatch(r"(?:INR\s*)?(\d+(?:,\d+)*(?:\.\d{1,2})?)\s*(?:rupees)?", evidence, re.I)
                        if match and re.search(r"rupees|INR", evidence, re.I):
                            numeric = Decimal(match[1].replace(",", ""))
                            if 0 < numeric < 10**10 and str(parsed.get("amount")) in {str(numeric), f"{numeric:.2f}"}:
                                fields["amount"] = str(numeric)
                    evidence = parsed.get("date_evidence")
                    if not dates and isinstance(evidence, str) and evidence in text:
                        try:
                            day = datetime.strptime(evidence, "%d %B %Y").date().isoformat()
                            if day == parsed.get("transaction_date"):
                                fields["transaction_date"] = day
                        except ValueError:
                            pass
                    if parsed.get("type") == "income" and fields.get("type") == "income":
                        label = parsed.get("category")
                        if isinstance(label, str) and label.casefold() in text.casefold() and 0 < len(label) <= 80:
                            fields["category"] = label
                    provider = "groq"
            except (APIError, ValueError, IndexError):
                provider = "local_fallback"
    if fields.get("type") == "expense":
        prediction = classify(fields["description"])
        if not prediction["manual_review"]:
            fields["category"] = prediction["category"]
    return {"fields": fields, "provider": provider,
            "missing": [key for key in ("type","amount","transaction_date","department","category") if not fields.get(key)]}
