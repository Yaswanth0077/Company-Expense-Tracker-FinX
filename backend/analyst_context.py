"""Request-local conversational scope and deterministic Analyst answers."""

import re
import pandas as pd


FOLLOWUP = re.compile(r"\b(?:that|those|same|it|these)\b", re.I)
ALL_MONTHS = re.compile(r"\b(?:all (?:available |reporting )?months|all time|entire (?:ledger|history)|every month)\b", re.I)
CAPABILITIES = ("I can summarize revenue, expenses and net surplus, compare reporting periods, break down spending, "
                "review budgets, forecast expenses, flag unusual transactions, and run read-only what-if scenarios.")


def basic_answer(message, context):
    text = message.casefold().strip(" !?.")
    if re.fullmatch(r"(?:hi|hello|hey|good (?:morning|afternoon|evening))(?: there| finx)?", text):
        return "Hi! Ask me about your finances, reporting periods, or what I can do."
    if re.fullmatch(r"(?:thanks|thank you|many thanks|cheers)(?: so much| very much| finx)?", text):
        return "You're welcome!"
    if re.search(r"\b(?:what can you (?:do|help with)|how can you help|capabilities|help(?: me)?|how do i use (?:this|analyst))\b", text) and not re.search(r"\b(?:budget|spend|expense|revenue|forecast|compare)\b", text):
        return CAPABILITIES
    if re.search(r"\b(?:what (?:financial )?data (?:do you have|is available)|what (?:reporting )?periods (?:are )?available)\b", text):
        months = context.available_months
        coverage = f"The synthetic demo ledger covers {months[0]} through {months[-1]} ({len(months)} reporting months). " if months else ""
        return coverage + "It includes posted revenue and expenses, expense categories, departments, and monthly budgets."
    definitions = {
        "revenue": "Revenue is what a business earns from sales or other income-generating activities before deducting expenses.",
        "expenses": "Expenses are costs the business incurs in running its operations.",
        "profit margin": "Profit margin measures how much of each unit of revenue remains as profit after expenses.",
        "net surplus": "Net surplus is revenue minus expenses. A negative surplus is a loss.",
        "budget utilization": "Budget utilization is the share of an allocated budget already spent.",
        "cash flow": "Cash flow measures cash moving into and out of a business. Profit measures revenue less expenses under the applicable accounting rules.",
        "working capital": "Working capital is current assets minus current liabilities. It helps measure short-term liquidity.",
    }
    topic = re.fullmatch(r"(?:what (?:is|does) |(?:explain|define) )(.+?)(?: mean)?", text)
    return definitions.get(topic[1]) if topic else None


def plan_question(message, history, context):
    """Resolve common offline questions without relying on provider output or session state."""
    text = message.casefold().replace("-", " ")

    def department(value):
        return next((name for name in context.departments
                     if re.search(r"(?<!\w)" + re.escape(name.casefold()) + r"(?!\w)", value)), None)

    def kind(value):
        if re.search(r"\bbudgets?\b", value):
            return "budget_status"
        if re.search(r"\b(?:categor(?:y|ies)|breakdown by category)\b", value):
            return "category_analysis"
        if re.search(r"\b(?:revenue|expenses?|spend(?:ing)?|surplus|profit|performance|compare)\b", value) or ALL_MONTHS.search(value):
            return "financial_summary"
        return None

    follow = bool(FOLLOWUP.search(text))
    prior = next((item.casefold() for item in reversed(history)
                  if not FOLLOWUP.search(item) and kind(item)), "") if follow else ""
    name = kind(text)
    if follow and prior and (not name or name == "financial_summary" and
                            not re.search(r"\b(?:revenue|expenses?|spend(?:ing)?|surplus|profit|performance)\b", text)):
        name = kind(prior)
    if not name or re.search(r"\b(?:why|forecast|anomal(?:y|ies)|unusual|what if|classify|predict)\b", text):
        return None
    args = {}
    selected_department = department(text) or department(prior)
    if selected_department:
        args["department"] = selected_department
    months = context.available_months
    anchor = context.default_month
    if prior:
        explicit = re.search(r"\b\d{4}-(?:0[1-9]|1[0-2])\b", prior)
        written = re.search(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december) \d{4}\b", prior)
        if explicit or written:
            anchor = str(pd.Period((explicit or written)[0], freq="M"))
        elif ALL_MONTHS.search(prior) and months:
            anchor = months[-1]
    if ALL_MONTHS.search(text):
        args["all_time"] = True
    elif re.search(r"\b(?:previous|last) year\b", text) and anchor:
        year = int(anchor[:4])
        suffixes = {month[5:] for month in months if month.startswith(str(year - 1))}
        matching = [month for month in months if month.startswith(str(year)) and month[5:] in suffixes
                    and (ALL_MONTHS.search(prior) or month <= anchor)]
        args["months"] = [f"{year - 1}-{month[5:]}" for month in matching] + matching
        if name == "financial_summary":
            args["group_by"] = "year"
    elif re.search(r"\b(?:previous|last) month\b", text) and anchor:
        preceding = str(pd.Period(anchor, freq="M") - 1)
        args.update({"months": [preceding, anchor]} if follow or "compar" in text else {"month": preceding})
    elif match := re.search(r"\b(?:last|latest) (\d+|two|three|four|five|six|twelve) (?:available )?months\b", text):
        count = match[1]
        args["last_months"] = int(count) if count.isdigit() else dict(two=2, three=3, four=4, five=5, six=6, twelve=12)[count]
    else:
        dates = re.findall(r"\b\d{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b", message)
        requested = re.findall(r"\b\d{4}-(?:0[1-9]|1[0-2])\b", message)
        if not requested:
            written = re.findall(r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december) \d{4}\b", text)
            requested = [str(pd.Period(item, freq="M")) for item in written]
        if len(dates) == 2:
            args.update(start_date=dates[0], end_date=dates[1])
        elif requested:
            args["months"] = requested
        elif match := re.search(r"\bq([1-4])\s+(20\d{2})\b", text):
            args.update(year=int(match[2]), quarter=int(match[1]))
        elif match := re.search(r"\b(20\d{2})\b", text):
            args["year"] = int(match[1])
    if name == "budget_status" and re.search(r"\b(?:exceed\w*|over budget|overspen\w*)\b", text):
        args["exceeded_only"] = True
    if name == "financial_summary" and (rank := re.search(r"\b(highest|lowest)\b", text)):
        args.update(ranking=rank[1], metric="revenue" if "revenue" in text else "expenses")
        if not any(key in args for key in ("months", "month", "year", "last_months")):
            args["all_time"] = True
    return name, args
