"""Exercise the real-mode gate and explicit organization scope over HTTP."""

import unittest
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient
from supabase_auth.errors import AuthApiError

import main
import company

ORG_A = "a9107c91-9314-436e-bfb5-637c378935b9"
ORG_B = "b12538c2-2abb-454f-aa78-746e7c3ce12d"
TX_B = "e371c347-20b0-47ca-b9d9-b4d146f46783"


class TenantIsolationTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.storage = MagicMock()
        self.storage.auth.get_user.return_value.user.id = "user-a"
        self.authenticated = {"Authorization": "Bearer verified"}
        self.member_query = self.storage.table.return_value.select.return_value
        self.memberships = self.member_query.eq.return_value.eq.return_value.limit.return_value.execute

    def test_real_gate_defaults_to_deny_and_demo_stays_separate(self):
        with (
            patch.object(main, "get_supabase", return_value=self.storage),
            patch.object(main, "real_data_enabled", return_value=False),
        ):
            real = self.client.get("/api/transactions", headers={**self.authenticated, "X-FinX-Organization": ORG_A})
            session = self.client.get("/api/session", headers=self.authenticated)
        self.assertEqual(real.status_code, 403)
        self.assertFalse(session.json()["real_data_enabled"])
        self.storage.table.assert_not_called()
        with patch.object(main, "get_supabase", side_effect=AssertionError("Demo touched real storage")):
            response = self.client.get("/api/demo/overview", params={"month": "2026-11"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data_mode"], "demo")

    def test_invalid_jwt_cannot_open_a_session(self):
        self.storage.auth.get_user.side_effect = AuthApiError("Invalid JWT", 401, "bad_jwt")
        with patch.object(main, "get_supabase", return_value=self.storage):
            response = self.client.get("/api/session", headers=self.authenticated)
        self.assertEqual(response.status_code, 401)
        self.storage.table.assert_not_called()

    def test_foreign_organization_is_denied_before_any_transaction_read_or_write(self):
        self.memberships.return_value.data = []
        headers = {**self.authenticated, "X-FinX-Organization": ORG_B}
        paths = [
            ("GET", "/api/transactions", None),
            ("POST", "/api/transactions", {"type": "expense", "amount": 10}),
            ("PUT", f"/api/transactions/{TX_B}", {"type": "expense", "amount": 10}),
            ("DELETE", f"/api/transactions/{TX_B}", None),
            ("GET", "/api/dashboard", None),
            ("GET", "/api/reports/monthly?month=2026-11", None),
            ("POST", "/api/chat", {"data_mode": "real", "message": "expenses"}),
        ]
        with (
            patch.object(main, "get_supabase", return_value=self.storage),
            patch.object(main, "real_data_enabled", return_value=True),
        ):
            for method, path, payload in paths:
                with self.subTest(method=method, path=path):
                    response = self.client.request(method, path, headers=headers, json=payload)
                    self.assertEqual(response.status_code, 403)
        self.assertTrue(all(call.args == ("organization_memberships",) for call in self.storage.table.call_args_list))
        self.member_query.eq.assert_called_with("user_id", "user-a")
        self.member_query.eq.return_value.eq.assert_called_with("organization_id", ORG_B)

    def test_member_cannot_delete_other_org_transaction_through_own_org(self):
        self.memberships.return_value.data = [{"organization_id": ORG_A}]
        transaction = self.storage.table.return_value.delete.return_value
        transaction.eq.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
        with (
            patch.object(main, "get_supabase", return_value=self.storage),
            patch.object(main, "real_data_enabled", return_value=True),
        ):
            response = self.client.delete(f"/api/transactions/{TX_B}",
                                          headers={**self.authenticated, "X-FinX-Organization": ORG_A})
        self.assertEqual(response.status_code, 404)
        transaction.eq.assert_called_once_with("id", TX_B)
        transaction.eq.return_value.eq.assert_called_once_with("user_id", "user-a")
        transaction.eq.return_value.eq.return_value.eq.assert_called_once_with("organization_id", ORG_A)

    def test_company_routes_deny_foreign_workspace_for_both_identities(self):
        storage = MagicMock()
        database = storage.__enter__.return_value
        membership = database.table.return_value.select.return_value
        membership.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
        month = "2026-11"
        transaction = {"type": "expense", "amount": 10, "category": "office",
                       "description": "Isolation fixture", "transaction_date": f"{month}-01"}
        paths = [
            ("GET", "/config", None),
            ("GET", f"/transactions?month={month}", None),
            ("POST", "/transactions", transaction),
            ("PUT", f"/transactions/{TX_B}", transaction),
            ("DELETE", f"/transactions/{TX_B}", None),
            ("GET", f"/overview?month={month}", None),
            ("PUT", "/budgets", {"month": month, "allocated_budget": 100}),
            ("GET", f"/report?month={month}", None),
            ("GET", f"/predictions?month={month}", None),
            ("POST", "/analyst", {"month": month, "message": "Show expenses"}),
            ("POST", "/what-if", {"month": month, "extra_expense": 10}),
        ]
        with (
            patch.object(company, "real_data_enabled", return_value=True),
            patch.object(company, "authenticated_user_id", side_effect=lambda header: header.split()[1]),
            patch.object(company, "user_storage", return_value=storage),
        ):
            for user, foreign_org in (("user-a", ORG_B), ("user-b", ORG_A)):
                headers = {"Authorization": f"Bearer {user}", "X-FinX-Organization": foreign_org}
                for method, path, payload in paths:
                    with self.subTest(user=user, method=method, path=path):
                        response = self.client.request(method, "/api/company" + path, headers=headers, json=payload)
                        self.assertEqual(response.status_code, 403)
                        self.assertIn("outside your authorized scope", response.json()["detail"])
                        membership.eq.assert_called_with("organization_id", foreign_org)
                        membership.eq.return_value.eq.assert_called_with("user_id", user)
        self.assertEqual(len(database.table.call_args_list), len(paths) * 2)
        self.assertTrue(all(call.args == ("organization_memberships",) for call in database.table.call_args_list))

    def test_demo_financial_pages_return_genuine_records(self):
        month = {"month": "2026-11"}
        with patch.object(main, "get_supabase", side_effect=AssertionError("Demo reached real storage")):
            ledger = self.client.get("/api/demo/transactions", params=month).json()["transactions"]
            overview = self.client.get("/api/demo/overview", params=month).json()
            departments = self.client.get("/api/demo/departments", params=month).json()["departments"]
            report = self.client.get("/api/demo/report", params=month).json()
            scenario = self.client.post("/api/demo/what-if", json={**month, "extra_expense": 100}).json()
        posted_expenses = sum(row["amount"] for row in ledger if row["type"] == "expense" and row["transaction_status"] == "posted")
        self.assertAlmostEqual(posted_expenses, float(overview["summary"]["total_expenses"]), places=2)
        self.assertAlmostEqual(posted_expenses, sum(row["actual_expenses_inr"] for row in departments), places=2)
        self.assertAlmostEqual(posted_expenses, float(report["total_expenses"]), places=2)
        self.assertAlmostEqual(float(scenario["projected_expenses"]), posted_expenses + 100, places=2)
