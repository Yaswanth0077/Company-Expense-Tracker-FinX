"""Exercise local FastAPI inference, artifact startup and real-data boundaries."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx
from fastapi.testclient import TestClient

import main
import ml_service


class MLIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)

    def test_lifespan_loads_each_artifact_once_per_worker(self):
        ml_service.get_ml_service.cache_clear()
        self.addCleanup(ml_service.get_ml_service.cache_clear)
        with patch.object(ml_service.joblib, "load", wraps=ml_service.joblib.load) as load:
            with TestClient(main.app) as client:
                self.assertEqual(load.call_count, 4)
                for _ in range(2):
                    self.assertEqual(client.get("/api/ml/performance").status_code, 200)
                self.assertEqual(load.call_count, 4)

    def test_metrics_match_local_evaluation_reports(self):
        ready = self.client.get("/api/ready")
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(ready.json(), {"status": "ready"})
        response = self.client.get("/api/ml/performance")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["evaluation_data"], "synthetic")
        for name, info in body["models"].items():
            report = json.loads((ml_service.ML_ROOT / "reports" / f"{name}_metrics.json").read_text(encoding="utf-8"))
            self.assertTrue(info["model_available"])
            self.assertTrue(info["metrics_available"])
            self.assertEqual(info["metrics"]["test"], report["test"])
        self.assertEqual(set(body["models"]), set(ml_service.ARTIFACTS))

    def test_all_local_endpoints_work_without_network_or_supabase(self):
        def forbidden(*args, **kwargs):
            raise AssertionError("Local inference attempted network access")

        with (
            patch.object(httpx.HTTPTransport, "handle_request", side_effect=forbidden),
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request", side_effect=forbidden),
            patch.object(main, "get_supabase", side_effect=forbidden),
            patch.dict(main.core_app.dependency_overrides, {main.require_org: lambda: None}),
            patch.object(main, "owned_records", return_value=[{"type": "expense", "amount": "20.00", "category": "food"}]),
        ):
            category = self.client.post("/api/ai/categorize",
                                        json={"type": "expense", "description": "Monthly AWS EC2 hosting charges."})
            forecast = self.client.get("/api/ml/forecasts", params={"department": "Engineering", "as_of": "2026-11-15"})
            anomalies = self.client.get("/api/ml/anomalies",
                                        params={"department": "Engineering", "month": "2026-11", "limit": 3})
            budget = self.client.get("/api/ml/budget-alerts",
                                      params={"department": "Engineering", "as_of": "2026-11-15"})
            chat = self.client.post("/api/chat", json={"data_mode": "demo", "message": "revenue", "month": "2026-11"})
            uncertain = self.client.post("/api/chat", json={"data_mode": "demo", "message": "zxqjv unrelated wording"})
            report = self.client.get("/api/reports/monthly?month=2026-11")
            scenario = self.client.post("/api/what-if", json={"extra_expense": "20"})
        for response in (category, forecast, anomalies, budget, chat, uncertain, report, scenario):
            self.assertEqual(response.status_code, 200, response.text)

        self.assertEqual(category.json()["corporate_category"], "Cloud and Infrastructure")
        forecast_body = forecast.json()
        self.assertEqual(forecast_body["data_mode"], "demo")
        self.assertEqual(len(forecast_body["forecasts"]), 4)
        self.assertTrue(all(row["forecast_inr"] >= 0 for row in forecast_body["forecasts"]))
        anomaly = anomalies.json()
        self.assertGreater(anomaly["scored"], 0)
        self.assertGreaterEqual(anomaly["flagged"], len(anomaly["transactions"]))
        self.assertEqual(len(anomaly["transactions"]), 3)
        self.assertTrue(all(row["anomaly_flag"] and row["anomaly_score"] > 0 for row in anomaly["transactions"]))
        projection = budget.json()
        self.assertAlmostEqual(projection["projected_expenses_inr"],
                               projection["actual_to_date_inr"] + projection["forecast_remaining_inr"], places=2)
        self.assertIn("9,674,681.06", chat.json()["answer"])
        self.assertIn("unsure", uncertain.json()["answer"])
        self.assertEqual(report.json()["ai_status"], "available")
        self.assertEqual(scenario.json()["explanation_status"], "available")

    def test_invalid_and_insufficient_inputs_fail_cleanly(self):
        requests = (
            ("/api/ml/forecasts", {"department": "Engineering", "as_of": "2024-12-02"}),
            ("/api/ml/forecasts", {"department": "Engineering", "as_of": "invalid"}),
            ("/api/ml/budget-alerts", {"department": "Other", "as_of": "2026-11-15"}),
            ("/api/ml/anomalies", {"department": "Engineering", "month": "2025-01"}),
        )
        for path, query in requests:
            with self.subTest(path=path, query=query):
                self.assertEqual(self.client.get(path, params=query).status_code, 422)
        response = self.client.post("/api/ai/categorize",
                                    json={"type": "expense", "description": "zzq zzzqv"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["manual_review"])
        self.assertEqual(response.json()["category"], "other_expense")

    def test_missing_artifacts_keep_health_available(self):
        with tempfile.TemporaryDirectory() as directory, self.assertLogs(ml_service.LOG, "WARNING"):
            missing = ml_service.MLService(Path(directory))
        with patch.object(main, "get_ml_service", return_value=missing):
            self.assertEqual(self.client.get("/api/health").status_code, 200)
            self.assertEqual(self.client.get("/api/ready").status_code, 503)
            response = self.client.get("/api/ml/performance")
            self.assertTrue(all(info["metrics"] is None for info in response.json()["models"].values()))
            self.assertEqual(self.client.post("/api/ai/categorize",
                                              json={"type": "expense", "description": "cloud hosting"}).status_code, 503)
            self.assertEqual(self.client.get("/api/ml/forecasts", params={
                "department": "Engineering", "as_of": "2026-11-15",
            }).status_code, 503)

    def test_new_real_department_endpoints_are_disabled_even_with_valid_auth(self):
        client = MagicMock()
        client.auth.get_user.return_value.user.id = "verified-owner"
        with patch.object(main, "get_supabase", return_value=client):
            for path, query in (
                ("/api/ml/forecasts", {"as_of": "2026-11-15"}),
                ("/api/ml/budget-alerts", {"as_of": "2026-11-15"}),
                ("/api/ml/anomalies", {"month": "2026-11"}),
            ):
                params = {**query, "department": "Engineering", "data_mode": "real"}
                self.assertEqual(self.client.get(path, params=params).status_code, 401)
                response = self.client.get(path, params=params, headers={"Authorization": "Bearer verified"})
                self.assertEqual(response.status_code, 403)
        self.assertEqual(client.auth.get_user.call_count, 3)
        client.table.assert_not_called()

    def test_all_real_transaction_routes_require_bearer_and_delete_is_owner_scoped(self):
        transaction_id = "62fe9f72-095f-41ee-8425-0b03b8e9f3a5"
        for verb, path, payload in (
            ("GET", "/api/dashboard", None), ("GET", "/api/transactions", None),
            ("POST", "/api/transactions", {"type": "expense", "amount": 10}),
            ("DELETE", f"/api/transactions/{transaction_id}", None),
            ("POST", "/api/budgets/compare", {"month": "2026-11", "income_budget": 0, "expense_budget": 0}),
            ("GET", "/api/insights?month=2026-11", None),
            ("GET", "/api/reports/monthly?month=2026-11", None),
            ("POST", "/api/what-if", {}),
        ):
            with self.subTest(path=path, method=verb):
                self.assertEqual(self.client.request(verb, path, json=payload).status_code, 401)

        client = MagicMock()
        client.auth.get_user.return_value.user.id = "verified-owner"
        query = client.table.return_value.delete.return_value
        query.eq.return_value.eq.return_value.execute.return_value.data = []
        with (patch.object(main, "get_supabase", return_value=client),
              patch.dict(main.core_app.dependency_overrides, {main.require_org: lambda: None})):
            response = self.client.delete(f"/api/transactions/{transaction_id}",
                                          headers={"Authorization": "Bearer verified"})
        self.assertEqual(response.status_code, 404)
        query.eq.assert_called_once_with("id", transaction_id)
        query.eq.return_value.eq.assert_called_once_with("user_id", "verified-owner")
