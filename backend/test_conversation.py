"""Exercise the local tool boundary without provider or database access."""

import json
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient
from openai import APITimeoutError, InternalServerError, RateLimitError

import conversation
import main


def completion(text=None, name=None, arguments=None):
    calls = []
    if name:
        tool = MagicMock(id="tool-result")
        tool.function = SimpleNamespace(name=name, arguments=json.dumps(arguments))
        tool.model_dump.return_value = {"id": "tool-result", "type": "function", "function": {
            "name": name, "arguments": tool.function.arguments}}
        calls.append(tool)
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=calls))])


def client_with(*responses):
    client = MagicMock()
    client.chat.completions.create.side_effect = responses
    return client


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)

    def ask(self, message, **extra):
        return self.client.post("/api/chat", json={"message": message, "data_mode": "demo",
                                                  "month": "2026-11", "conversational": True, **extra}).json()

    def test_follow_up_comparison_is_calculated_and_rejects_invented_figures(self):
        provider = client_with(completion(name="financial_summary", arguments={"months": ["2026-11", "2026-10"]}),
                               completion("Revenue increased by 999999999 INR."))
        with patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT)):
            result = self.ask("Compare that with October", history=["What was November revenue?"])
        self.assertEqual(result["response_mode"], "groq")
        self.assertNotIn("999999999", result["answer"])
        rows = result["tables"][0]["rows"]
        self.assertEqual(rows[0][:2], ["2026-10", "8022150.74"])
        self.assertEqual(rows[1][:2], ["2026-11", "9674681.06"])
        self.assertEqual(rows[1][4], "1652530.32")
        messages = provider.chat.completions.create.call_args.kwargs["messages"]
        self.assertIn({"role": "user", "content": "What was November revenue?"}, messages)

    def test_python_simulation_and_clarification(self):
        provider = client_with(completion(name="simulate_what_if", arguments={
            "month": "2026-11", "expense_change_percent": 10}), completion("The higher expenses lower profit."),
                               completion("Which department should I use?"))
        with patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT)):
            result = self.ask("What if expenses rise by ten percent?")
            followup = self.ask("How will we do?")
        self.assertEqual(result["tables"][0]["rows"][0][-1], "2523939.08")
        self.assertEqual(followup["status"], "clarify")
        self.assertIn("Which department", followup["answer"])

    def test_unknown_tools_invalid_arguments_and_tool_bound(self):
        provider = client_with(
            completion(name="run_sql", arguments={"query": "DELETE"}),
            completion(name="financial_summary", arguments={"months": ["2026-11"], "organization": "other"}),
            completion(name="financial_summary", arguments={"months": ["2026-13"]}),
            completion(name="financial_summary", arguments={"months": ["2026-11"]}),
        )
        with patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT)):
            result = self.ask("Revenue in November 2026")
        self.assertEqual(result["provider_status"], "tool_limit")
        self.assertEqual(result["provider_outcome"], "partial")
        self.assertEqual(provider.chat.completions.create.call_count, 4)

    def test_provider_errors_return_local_answers(self):
        request = httpx.Request("POST", conversation.GROQ_URL)
        rate_limit = RateLimitError("Too many requests", response=httpx.Response(429, request=request), body=None)
        for error, status in ((APITimeoutError(request=request), "timeout"), (rate_limit, "rate_limited")):
            with self.subTest(status=status), patch.object(
                conversation, "groq_client", return_value=(client_with(error, error), conversation.DEFAULT)
            ):
                result = self.ask("Revenue in November 2026")
                self.assertEqual(result["provider_status"], status)
                self.assertEqual(result["response_mode"], "local")
                self.assertIn("9,674,681.06", result["answer"])

    def test_rate_limit_after_calculation_preserves_verified_table(self):
        request = httpx.Request("POST", conversation.GROQ_URL)
        rate_limit = RateLimitError("Too many requests", response=httpx.Response(429, request=request), body=None)
        provider = client_with(completion(name="financial_summary", arguments={}), rate_limit)
        with patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT)):
            result = self.ask("Show total revenue and expenses")
        self.assertEqual(result["provider_status"], "rate_limited")
        self.assertEqual(result["provider_outcome"], "partial")
        self.assertEqual(result["provider_http_status"], 429)
        self.assertEqual(result["tables"][0]["rows"][0][:4],
                         ["2026-11", "9674681.06", "6500674.53", "3174006.53"])

    def test_ordered_conversation_with_mocked_provider_outage(self):
        request = httpx.Request("POST", conversation.GROQ_URL)
        unavailable = InternalServerError("Unavailable", response=httpx.Response(503, request=request), body=None)
        provider = client_with(*([unavailable] * 8))
        questions = [
            "Hi", "What can you do?", "What financial data do you have?",
            "What are Engineering's biggest expense categories?", "All months data",
            "Show Engineering expenses for all months", "Compare that with the previous year",
            "Show overall company performance", "Thank you",
        ]
        answers = []
        with (patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT)),
              patch.object(conversation, "sleep")):
            for index, question in enumerate(questions):
                answers.append(self.ask(question, history=questions[max(0, index - 6):index]))
            other_session = self.ask("Compare spending with the previous month")
            unanchored = self.ask("Compare that with the previous year")
        for index in (0, 1, 2, 8):
            self.assertEqual(answers[index]["provider_outcome"], "not_used")
            self.assertFalse(answers[index]["tables"])
        self.assertIn("summarize revenue", answers[1]["answer"])
        self.assertIn("24 reporting months", answers[2]["answer"])
        self.assertIn("category contributions", answers[3]["tables"][0]["title"])
        self.assertEqual(answers[3]["provider_http_status"], 503)
        self.assertEqual(answers[3]["provider_outcome"], "fallback")
        self.assertEqual(len(answers[4]["tables"][0]["rows"]), 24)
        self.assertIn("Company", answers[4]["tables"][0]["title"])
        self.assertEqual(answers[4]["findings"][0]["expenses_inr"], "153523000.66")
        self.assertEqual(answers[5]["findings"][0]["expenses_inr"], "36849259.69")
        self.assertEqual([row[0] for row in answers[6]["tables"][0]["rows"]], ["2025", "2026"])
        self.assertIn("Engineering", answers[6]["tables"][0]["title"])
        self.assertEqual(answers[7]["tables"][0]["rows"][0][:4],
                         ["2026-11", "9674681.06", "6500674.53", "3174006.53"])
        self.assertIn("Company", other_session["tables"][0]["title"])
        self.assertIn("Which financial result", unanchored["answer"])
        self.assertFalse(unanchored["tables"])
        self.assertEqual(provider.chat.completions.create.call_count, 6)

    def test_explicit_followup_inherits_category_but_new_turn_sends_no_history(self):
        request = httpx.Request("POST", conversation.GROQ_URL)
        limited = RateLimitError("Limited", response=httpx.Response(429, request=request), body=None)
        provider = client_with(limited, limited)
        history = ["What are Engineering's biggest expense categories?"]
        with patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT)):
            followup = self.ask("Show that for all months", history=history)
            fresh = self.ask("Which departments exceeded their budgets?", history=history)
        self.assertIn("category contributions · Engineering", followup["tables"][0]["title"])
        self.assertEqual(fresh["findings"][0]["count"], 4)
        self.assertNotIn(history[0], str(provider.chat.completions.create.call_args.kwargs["messages"]))

    def test_short_throttle_retries_once_and_marks_recovery_as_success(self):
        request = httpx.Request("POST", conversation.GROQ_URL)
        limited = RateLimitError("Limited", response=httpx.Response(
            429, request=request, headers={"Retry-After": "0.4"}), body=None)
        provider = client_with(limited, completion(name="financial_summary", arguments={}),
                               completion("Here are the results."))
        with (patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT)),
              patch.object(conversation, "sleep") as wait, patch.object(conversation, "RATE_LIMIT_UNTIL", {})):
            result = self.ask("Show overall company performance")
        wait.assert_called_once_with(0.4)
        self.assertEqual(result["provider_outcome"], "success")
        self.assertEqual(result["provider_http_status"], 200)
        self.assertEqual(provider.chat.completions.create.call_count, 3)

    def test_demo_sensitive_text_skips_groq_and_real_chat_requires_auth(self):
        with patch.object(conversation, "groq_client", side_effect=AssertionError("Unexpected external call")):
            result = self.ask("Send the amounts to private@example.invalid")
            self.assertEqual(result["provider_status"], "external_not_authorized")

            response = self.client.post("/api/chat", json={"message": "Revenue", "month": "2026-11",
                                                            "data_mode": "real", "conversational": True})
            self.assertEqual(response.status_code, 401)

    def test_demo_tools_use_real_allocations_categories_and_ml_outputs(self):
        requested = (
            ("budget_status", {"months": ["2026-11"], "department": "Engineering"}),
            ("category_analysis", {"month": "2026-11", "department": "Engineering"}),
            ("forecast_expenses", {"month": "2026-11", "department": "Engineering"}),
            ("review_anomalies", {"month": "2026-11", "department": "Engineering"}),
        )
        outputs = []
        for name, arguments in requested:
            provider = client_with(completion(name=name, arguments=arguments),
                                   completion("Here are the calculated results."))
            with patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT)):
                outputs.append(self.ask("Analyze Engineering")["tables"][0]["rows"])
        self.assertEqual(outputs[0][0][2:4], ["1567979.57", "1382940.65"])
        self.assertTrue(outputs[1])
        self.assertEqual(len(outputs[2]), 4)
        self.assertEqual(outputs[3][0][1], "71")

    def test_period_discovery_and_all_months_use_every_posted_ledger_month(self):
        provider = client_with(
            completion(name="reporting_periods", arguments={}),
            completion(name="financial_summary", arguments={"all_time": True}),
            completion("Here are the recorded monthly results."),
        )
        with patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT)):
            result = self.ask("Discover reporting periods and summarize historical performance")
        ledger = main.get_ml_service().demo_ledger()
        posted = ledger.records.loc[ledger.records["transaction_status"].eq("posted")].copy()
        posted["month"] = posted["date"].dt.strftime("%Y-%m")
        totals = posted.groupby(["month", "transaction_type"])["amount_inr"].sum()
        months = sorted(set(posted["month"]) | set(ledger.budgets["month"]))
        self.assertEqual([row[0] for row in result["tables"][0]["rows"]], months)
        self.assertEqual([row[0] for row in result["tables"][1]["rows"]], months)
        self.assertEqual(result["charts"][0]["labels"], months)
        for month, revenue, expenses, surplus, *_ in result["tables"][1]["rows"]:
            self.assertEqual(Decimal(revenue), totals.get((month, "income"), 0))
            self.assertEqual(Decimal(expenses), totals.get((month, "expense"), 0))
            self.assertEqual(Decimal(surplus), Decimal(revenue) - Decimal(expenses))

    def test_validated_periods_and_exact_date_boundaries(self):
        from financial_tools import demo_tools
        service = main.get_ml_service()
        ledger = service.demo_ledger()
        tools = demo_tools(service, ledger, "2026-11")
        for args, expected in (
            ({}, ["2026-11"]),
            ({"last_months": 3}, ["2026-09", "2026-10", "2026-11"]),
            ({"year": 2026, "quarter": 4}, ["2026-10", "2026-11"]),
            ({"year": 2026, "group_by": "year"}, ["2026"]),
        ):
            with self.subTest(args=args):
                result = tools.execute("financial_summary", conversation.Summary(**args))
                self.assertEqual([row[0] for row in result["rows"]], expected)
        day = "2026-11-12"
        result = tools.execute("financial_summary", conversation.Summary(start_date=day, end_date=day))
        posted = ledger.records
        posted = posted.loc[posted["date"].dt.strftime("%Y-%m-%d").eq(day) &
                            posted["transaction_status"].eq("posted")]
        self.assertEqual(int(result["rows"][0][-1]), len(posted))
        self.assertEqual(Decimal(result["rows"][0][2]),
                         posted.loc[posted["transaction_type"].eq("expense"), "amount_inr"].sum())
