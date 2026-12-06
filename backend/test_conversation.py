"""Exercise the local tool boundary without provider or database access."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient
from openai import APITimeoutError, RateLimitError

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
        self.assertEqual(result["response_mode"], "local")
        self.assertEqual(provider.chat.completions.create.call_count, 4)

    def test_provider_errors_return_local_answers(self):
        request = httpx.Request("POST", conversation.GROQ_URL)
        rate_limit = RateLimitError("Too many requests", response=httpx.Response(429, request=request), body=None)
        for error, status in ((APITimeoutError(request=request), "timeout"), (rate_limit, "rate_limited")):
            with self.subTest(status=status), patch.object(
                conversation, "groq_client", return_value=(client_with(error), conversation.DEFAULT)
            ):
                result = self.ask("Revenue in November 2026")
                self.assertEqual(result["provider_status"], status)
                self.assertEqual(result["response_mode"], "local")
                self.assertIn("9,674,681.06", result["answer"])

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
