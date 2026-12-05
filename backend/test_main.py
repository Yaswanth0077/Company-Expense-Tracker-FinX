from decimal import Decimal
import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import main


class FinanceApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)

    def test_health_endpoint(self):
        response = self.client.get("/api/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_dashboard_uses_decimal_totals(self):
        records = [
            {"type": "income", "amount": "1000.25"},
            {"type": "expense", "amount": "200.10"},
        ]
        with patch.object(main, "fetch_all_transactions", return_value=records):
            response = self.client.get("/api/dashboard")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Decimal(response.json()["net_profit"]), Decimal("800.15"))
        self.assertEqual(Decimal(response.json()["profit_margin"]), Decimal("80.00"))

    def test_budget_comparison_uses_actual_month_totals(self):
        records = [
            {"type": "income", "amount": "900.00"},
            {"type": "expense", "amount": "300.00"},
        ]
        with patch.object(main, "fetch_all_transactions", return_value=records):
            response = self.client.post(
                "/api/budgets/compare",
                json={
                    "month": "2026-03",
                    "income_budget": "1000.00",
                    "expense_budget": "250.00",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["income"]["remaining"], "100.00")
        self.assertEqual(response.json()["expenses"]["remaining"], "-50.00")

    def test_insights_return_python_calculations_without_llm(self):
        records = [
            {"type": "income", "amount": "1000.00"},
            {"type": "expense", "amount": "60.00", "category": "food"},
            {"type": "expense", "amount": "40.00", "category": "utilities"},
        ]
        with (
            patch.object(main, "fetch_all_transactions", return_value=records),
            patch.object(main, "get_llm", return_value=None),
        ):
            response = self.client.get("/api/insights?month=2026-03")

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["ai_status"], "unavailable")
        self.assertEqual(result["total_income"], "1000.00")
        self.assertEqual(result["total_expenses"], "100.00")
        self.assertEqual(result["net_profit"], "900.00")
        self.assertEqual(result["top_spending_categories"][0]["category"], "food")
        self.assertEqual(
            result["top_spending_categories"][0]["percent_of_expenses"], "60.00"
        )

    def test_monthly_report_returns_structured_data_without_llm(self):
        records = [
            {"type": "income", "amount": "500.00"},
            {"type": "expense", "amount": "125.00", "category": "software"},
        ]
        with (
            patch.object(main, "fetch_all_transactions", return_value=records),
            patch.object(main, "get_llm", return_value=None),
        ):
            response = self.client.get("/api/reports/monthly?month=2026-03")

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["summary"]["net_profit"], "375.00")
        self.assertEqual(result["summary"]["profit_margin"], "75.00")
        self.assertEqual(result["category_breakdown"][0]["category"], "software")
        self.assertEqual(result["recommendations"], [])

    def test_category_budget_alert_thresholds(self):
        records = [
            {"type": "expense", "amount": "80.00", "category": "food"},
            {"type": "expense", "amount": "100.00", "category": "utilities"},
            {"type": "expense", "amount": "101.00", "category": "housing"},
            {"type": "expense", "amount": "20.00", "category": "transportation"},
        ]
        budgets = [
            {"category": "food", "budget_amount": "100.00"},
            {"category": "utilities", "budget_amount": "100.00"},
            {"category": "housing", "budget_amount": "100.00"},
            {"category": "transportation", "budget_amount": "0.00"},
        ]
        with (
            patch.object(main, "fetch_all_transactions", return_value=records),
            patch.object(main, "category_budget_rows", return_value=budgets),
        ):
            response = self.client.get("/api/budgets/alerts?month=2026-03")

        self.assertEqual(response.status_code, 200)
        alerts = {item["category"]: item for item in response.json()["alerts"]}
        self.assertEqual(alerts["food"]["status"], "warning")
        self.assertEqual(alerts["utilities"]["status"], "warning")
        self.assertEqual(alerts["housing"]["status"], "exceeded")
        self.assertEqual(alerts["transportation"]["status"], "exceeded")
        self.assertIsNone(alerts["transportation"]["percent_used"])

    def test_category_budget_saves_normalized_amount_and_category(self):
        client = MagicMock()
        with patch.object(main, "get_supabase", return_value=client):
            response = self.client.put(
                "/api/budgets/categories",
                json={
                    "month": "2026-03",
                    "category": "  food ",
                    "budget_amount": "400",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["category"], "food")
        client.table.return_value.upsert.assert_called_once_with(
            {
                "month": "2026-03",
                "category": "food",
                "budget_amount": "400.00",
            },
            on_conflict="month,category",
        )

    def test_category_budget_rejects_blank_categories(self):
        response = self.client.put(
            "/api/budgets/categories",
            json={
                "month": "2026-03",
                "category": "  ",
                "budget_amount": "400",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_demo_transactions_are_deterministic_and_scoped_to_november_2026(self):
        first = main.generate_demo_transactions()
        second = main.generate_demo_transactions()

        self.assertEqual(first, second)
        self.assertEqual(len(first), 36)
        self.assertEqual(
            {row["transaction_date"][:7] for row in first}, {"2026-11"}
        )
        self.assertTrue(any(row["type"] == "income" for row in first))
        self.assertTrue(any(row["type"] == "expense" for row in first))

    def test_demo_chat_uses_sample_data_without_touching_supabase(self):
        with (
            patch.object(
                main,
                "get_supabase",
                side_effect=AssertionError("demo mode must not access Supabase"),
            ),
            patch.object(main, "ask_llm", return_value="Food is the largest expense category."),
        ):
            response = self.client.post(
                "/api/chat",
                json={
                    "message": "Where am I spending the most?",
                    "data_mode": "demo",
                },
            )

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["data_mode"], "demo")
        self.assertEqual(result["month"], "2026-11")
        self.assertIn("Sample transactions", result["data_source"])
        self.assertEqual(result["summary"]["transaction_count"], 36)
        self.assertGreater(Decimal(result["summary"]["total_income"]), 0)
        self.assertGreater(Decimal(result["summary"]["total_expenses"]), 0)
        self.assertEqual(result["category_breakdown"][0]["category"], "payroll")
        self.assertNotIn("budget_status", result)

    def test_real_chat_uses_only_the_authenticated_users_month(self):
        records = [
            {
                "id": "owned-1",
                "user_id": "verified-user",
                "type": "expense",
                "amount": "18.25",
                "category": "food",
                "description": "Owned lunch",
                "transaction_date": "2026-11-03",
            }
        ]
        with (
            patch.object(
                main, "authenticated_user_id", return_value="verified-user"
            ),
            patch.object(
                main, "fetch_user_transactions", return_value=records
            ) as fetch_user,
            patch.object(
                main, "ask_llm", return_value="Food is the recorded expense category."
            ),
        ):
            response = self.client.post(
                "/api/chat",
                headers={"Authorization": "Bearer valid-token"},
                json={
                    "message": "Where did I spend?",
                    "data_mode": "real",
                    "month": "2026-11",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            fetch_user.call_args.args, ("verified-user", "2026-11")
        )
        self.assertEqual(response.json()["summary"]["transaction_count"], 1)
        self.assertEqual(
            response.json()["data_source"],
            "Your authenticated Supabase transactions",
        )

    def test_authenticated_user_id_comes_from_supabase_token_validation(self):
        client = MagicMock()
        client.auth.get_user.return_value.user.id = "verified-user"
        with patch.object(main, "get_supabase", return_value=client):
            user_id = main.authenticated_user_id("Bearer verified-token")

        self.assertEqual(user_id, "verified-user")
        client.auth.get_user.assert_called_once_with("verified-token")

    def test_real_transaction_fetch_is_filtered_by_verified_user_id(self):
        client = MagicMock()
        query = client.table.return_value.select.return_value
        execution = (
            query.eq.return_value.gte.return_value.lt.return_value.order
            .return_value.range.return_value.execute
        )
        execution.return_value.data = [
            {"id": "owned-1", "user_id": "user-1", "type": "expense", "amount": "5"}
        ]
        with patch.object(main, "get_supabase", return_value=client):
            records = main.fetch_user_transactions("user-1", "2026-11")

        self.assertEqual(records[0]["user_id"], "user-1")
        query.eq.assert_called_once_with("user_id", "user-1")
        query.eq.return_value.gte.assert_called_once_with(
            "transaction_date", "2026-11-01"
        )
        query.eq.return_value.gte.return_value.lt.assert_called_once_with(
            "transaction_date", "2026-12-01"
        )

    def test_transaction_list_omits_supabase_owner_id_from_response(self):
        client = MagicMock()
        query = client.table.return_value.select.return_value
        query.gte.return_value.lt.return_value.order.return_value.range.return_value.execute.return_value.data = [
            {
                "id": "owned-1",
                "user_id": "verified-user",
                "type": "expense",
                "amount": "18.25",
                "category": "food",
                "transaction_date": "2026-12-03",
            }
        ]
        with patch.object(main, "get_supabase", return_value=client):
            response = self.client.get(
                "/api/transactions?month=2026-12",
                headers={"Origin": "http://localhost:5173"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["access-control-allow-origin"],
            "http://localhost:5173",
        )
        self.assertNotIn("user_id", response.json()[0])

    def test_authenticated_transaction_create_uses_verified_user_id(self):
        client = MagicMock()
        client.table.return_value.insert.return_value.execute.return_value.data = [
            {
                "id": "created-1",
                "type": "expense",
                "amount": "18.25",
                "category": "food",
                "description": "Lunch",
                "transaction_date": "2026-11-03",
            }
        ]
        with (
            patch.object(
                main, "authenticated_user_id", return_value="verified-user"
            ),
            patch.object(main, "get_supabase", return_value=client),
        ):
            response = self.client.post(
                "/api/transactions",
                headers={"Authorization": "Bearer verified-token"},
                json={
                    "type": "expense",
                    "amount": "18.25",
                    "category": "food",
                    "description": "Lunch",
                    "transaction_date": "2026-11-03",
                },
            )

        self.assertEqual(response.status_code, 201)
        payload = client.table.return_value.insert.call_args.args[0]
        self.assertEqual(payload["user_id"], "verified-user")

    def test_empty_real_chat_returns_calculations_without_calling_llm(self):
        with (
            patch.object(
                main, "authenticated_user_id", return_value="verified-user"
            ),
            patch.object(main, "fetch_user_transactions", return_value=[]),
            patch.object(main, "ask_llm") as llm,
        ):
            response = self.client.post(
                "/api/chat",
                headers={"Authorization": "Bearer valid-token"},
                json={"message": "How did I do?", "data_mode": "real"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("No transactions were found", response.json()["answer"])
        self.assertEqual(response.json()["summary"]["transaction_count"], 0)
        llm.assert_not_called()

    def test_chat_rejects_invalid_mode_and_unverified_user_id(self):
        invalid_mode = self.client.post(
            "/api/chat",
            json={"message": "Question", "data_mode": "other"},
        )
        injected_id = self.client.post(
            "/api/chat",
            json={
                "message": "Question",
                "data_mode": "real",
                "user_id": "attacker-selected-id",
            },
        )

        self.assertEqual(invalid_mode.status_code, 422)
        self.assertEqual(injected_id.status_code, 422)

    def test_real_chat_requires_a_valid_bearer_token(self):
        response = self.client.post(
            "/api/chat",
            json={"message": "Question", "data_mode": "real"},
        )
        self.assertEqual(response.status_code, 401)

    def test_chat_surfaces_groq_failures(self):
        with (
            patch.object(
                main, "authenticated_user_id", return_value="verified-user"
            ),
            patch.object(
                main,
                "fetch_user_transactions",
                return_value=[
                    {
                        "type": "expense",
                        "amount": "20.00",
                        "category": "food",
                        "transaction_date": "2026-11-02",
                    }
                ],
            ),
            patch.object(
                main,
                "ask_llm",
                side_effect=main.HTTPException(status_code=502, detail="Groq failed"),
            ),
        ):
            response = self.client.post(
                "/api/chat",
                headers={"Authorization": "Bearer valid-token"},
                json={"message": "Question", "data_mode": "real", "month": "2026-11"},
            )
        self.assertEqual(response.status_code, 502)

    def test_missing_category_budget_table_returns_actionable_error(self):
        client = MagicMock()
        client.table.return_value.select.return_value.eq.return_value.execute.side_effect = (
            main.APIError(
                {
                    "message": "relation does not exist",
                    "code": "42P01",
                    "details": None,
                    "hint": None,
                }
            )
        )
        with patch.object(main, "get_supabase", return_value=client):
            response = self.client.get(
                "/api/budgets/alerts?month=2026-03",
                headers={"Origin": "http://localhost:5173"},
            )

        self.assertEqual(response.status_code, 503)
        self.assertIn("Apply backend/schema.sql", response.json()["detail"])
        self.assertEqual(
            response.headers["access-control-allow-origin"],
            "http://localhost:5173",
        )

    def test_cors_allows_local_vite_frontend(self):
        response = self.client.options(
            "/api/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers["access-control-allow-origin"],
            "http://localhost:5173",
        )

    def test_cors_headers_are_present_on_unhandled_api_errors(self):
        client = TestClient(main.app, raise_server_exceptions=False)
        with patch.object(
            main, "transaction_query", side_effect=RuntimeError("database unavailable")
        ):
            response = client.get(
                "/api/transactions",
                headers={"Origin": "http://localhost:5173"},
            )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            response.headers["access-control-allow-origin"],
            "http://localhost:5173",
        )

    def test_categorization_returns_only_allowed_structured_categories(self):
        with patch.object(main, "ask_llm", return_value='{"category":"food"}'):
            response = self.client.post(
                "/api/ai/categorize",
                json={"type": "expense", "description": "Lunch"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"category": "food"})

        with patch.object(main, "ask_llm", return_value='{"category":"salary"}'):
            response = self.client.post(
                "/api/ai/categorize",
                json={"type": "expense", "description": "Lunch"},
            )
        self.assertEqual(response.status_code, 502)

    def test_missing_llm_key_is_reported_without_breaking_finance_routes(self):
        with patch.object(main, "get_llm", return_value=None):
            response = self.client.post(
                "/api/ai/categorize",
                json={"type": "expense", "description": "Lunch"},
            )
        self.assertEqual(response.status_code, 503)
        self.assertIn("LLM is not configured", response.json()["detail"])

    def test_legacy_assistant_delegates_to_authenticated_real_chat(self):
        with patch.object(
            main, "chat", return_value={"answer": "Based on saved records."}
        ) as chat:
            response = self.client.post(
                "/api/ai/assistant",
                headers={"Authorization": "Bearer valid-token"},
                json={"question": "What did I spend?"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"answer": "Based on saved records."})
        self.assertEqual(chat.call_args.args[0].data_mode, "real")
        self.assertEqual(chat.call_args.args[1], "Bearer valid-token")

    def test_what_if_projects_costs_in_python_without_llm(self):
        records = [
            {"type": "income", "amount": "1000.00"},
            {"type": "expense", "amount": "200.00"},
        ]
        with (
            patch.object(main, "fetch_all_transactions", return_value=records),
            patch.object(main, "get_llm", return_value=None),
        ):
            response = self.client.post(
                "/api/what-if",
                json={
                    "month": "2026-03",
                    "income_change_percent": "10",
                    "expense_change_percent": "5",
                    "extra_expense": "50.25",
                    "hiring_cost": "400.00",
                },
            )

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(Decimal(result["projected_income"]), Decimal("1100.00"))
        self.assertEqual(Decimal(result["projected_expenses"]), Decimal("660.25"))
        self.assertEqual(Decimal(result["projected_profit"]), Decimal("439.75"))
        self.assertEqual(result["explanation_status"], "llm_unavailable")
        self.assertIsNone(result["explanation"])

    def test_invalid_budget_and_negative_scenario_costs_are_rejected(self):
        budget = self.client.post(
            "/api/budgets/compare",
            json={
                "month": "2026-13",
                "income_budget": "100",
                "expense_budget": "50",
            },
        )
        scenario = self.client.post("/api/what-if", json={"hiring_cost": "-1"})
        self.assertEqual(budget.status_code, 422)
        self.assertEqual(scenario.status_code, 422)


if __name__ == "__main__":
    unittest.main()
