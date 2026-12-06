"""Intent utterance families. Keep each family in one evaluation partition."""

from catalog import DEPARTMENTS

# First four families train the classifier. The last two are held out.
PATTERNS = {
    "total_expenses": (
        "How much did we spend {period}?", "Give me overall costs {period}.",
        "What's the company-wide outgo {period}?", "Pull the expense total {period}.",
        "What left the business to cover costs {period}?", "How big was the outgoing spend {period}?"),
    "total_revenue": (
        "How much revenue came in {period}?", "Show all sales receipts {period}.",
        "What did customers pay us {period}?", "Give me the income total {period}.",
        "What was our top-line figure {period}?", "How much did the business bring in {period}?"),
    "operating_surplus": (
        "How much was left after expenses {period}?", "Show revenue minus costs {period}.",
        "Did we operate at a surplus {period}?", "Give me the operating result {period}.",
        "How far above our outgo did receipts land {period}?", "What did we clear after paying the bills {period}?"),
    "department_spending": (
        "How much did {department} spend {period}?", "Pull the costs booked to {department} {period}.",
        "I'd like {department}'s expense total {period}.", "Show all outgo for {department} {period}.",
        "What did it cost to run {department} {period}?", "How large were charges assigned to {department} {period}?"),
    "budget_status": (
        "How much of {department}'s budget remains {period}?", "Show {department}'s utilization {period}.",
        "Where does {department} stand against its allocation {period}?", "Check {department}'s budget balance {period}.",
        "How much spending room does {department} have {period}?", "Has {department} used up its allowance {period}?"),
    "overspending_risk": (
        "Will {department} overspend {period}?", "Flag a likely budget breach for {department} {period}.",
        "How likely is {department} to exceed its limit {period}?", "Check projected budget pressure in {department} {period}.",
        "Is {department} on track to blow through its allocation {period}?", "Could {department} run out of spending room {period}?"),
    "expense_forecasting": (
        "Forecast expenses for {department} {period}.", "Estimate what {department} will spend {period}.",
        "What will {department}'s costs look like {period}?", "Project upcoming {department} invoices {period}.",
        "Where is the cost trend taking {department} {period}?", "What outgo should we plan for in {department} {period}?"),
    "anomaly_review": (
        "Find unusual charges in {department} {period}.", "Show spending anomalies {period}.",
        "Any duplicate payments worth checking {period}?", "Flag suspicious invoice patterns for {department} {period}.",
        "Which entries look out of character {period}?", "What payments should I investigate for irregular activity {period}?"),
    "category_breakdown": (
        "Break down spending by category {period}.", "Group {department}'s expenses into buckets {period}.",
        "What share went to each expense type {period}?", "Show the spending mix for {department} {period}.",
        "How were costs distributed across the ledger headings {period}?", "Which buckets account for the outgo {period}?"),
    "monthly_comparison": (
        "Compare {department}'s spending {period} with the previous month.",
        "Show the month-on-month change in expenses {period}.",
        "Were costs higher {period} than a month earlier?", "Give me the monthly expense delta for {department} {period}.",
        "How does {department}'s outgo {period} stack up against the preceding month?",
        "What changed in spend from the prior month to the figures {period}?"),
    "top_expenses": (
        "List the biggest individual payments {period}.", "Which invoices had the highest amounts {period}?",
        "Rank the five priciest expense entries {period}.", "Show the largest charges for {department} {period}.",
        "Which single debits topped the ledger {period}?", "What were the costliest individual outlays {period}?"),
    "financial_recommendations": (
        "Where could {department} cut costs based on spend {period}?", "Suggest cost controls using figures {period}.",
        "What should we do to improve our margins using results {period}?",
        "Recommend savings opportunities for {department} based on charges {period}.",
        "Which spending habits would you change after reviewing activity {period}?",
        "What practical steps could reduce overhead given the pattern {period}?"),
    "out_of_scope": (
        "What was the weather {period}?", "Can you draft a poem about {department}?",
        "Tell me the cricket scores {period}.", "Reset the Wi-Fi password for {department}.",
        "What should I cook for dinner?", "Can you translate this wedding invitation?"),
}

PREFIXES = ("", "Quick check: ", "Can you help? ", "For my notes: ", "One thing — ",
            "Before the meeting, ", "When you get a chance, ", "Hi team. ", "Need a quick answer. ",
            "For our review: ", "Just wondering: ", "Could you check? ", "A question for you: ",
            "For the next meeting: ", "Following up: ", "I need to know. ", "A quick query: ",
            "Checking something: ", "Help me confirm. ", "For context: ", "I was asked this: ",
            "Before I forget: ", "For my prep: ", "Mind helping? ", "Here's my question: ",
            "Please clarify: ")
SUFFIXES = ("", " A short answer is fine.", " Thanks.", " I need this for a meeting.",
            " Just the headline is enough.", " Could you confirm?", " This is for my notes.")
PARTITIONS = ("train", "validation", "test")


def build_intents(rng, months):
    periods = ["this month", "last month", "in the current quarter", "next month"]
    periods.extend(f"in {month:%B %Y}" for month in months)
    rows = []
    for label, families in PATTERNS.items():
        for index, pattern in enumerate(families):
            split = PARTITIONS[max(0, index - 3)]
            candidates = {
                f"{prefix}{pattern.format(period=period, department=department)}{suffix}"
                for period in periods
                for department in DEPARTMENTS
                for prefix in PREFIXES
                for suffix in SUFFIXES
            }
            for question in rng.sample(sorted(candidates), 26):
                rows.append({
                    "question": question, "intent": label,
                    "paraphrase_family": f"{label}:{index + 1}", "split": split,
                })
    rng.shuffle(rows)
    return rows
