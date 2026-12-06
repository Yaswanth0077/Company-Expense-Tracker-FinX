from datetime import date
from decimal import Decimal
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import main


class ForecastDashboardTests(unittest.TestCase):
    def test_history_stops_at_cutoff_and_budget_matches_existing_projection(self):
        client = TestClient(main.app)
        params = {"as_of": "2026-11-15", "department": "Engineering"}
        data = client.get("/api/demo/forecast-dashboard", params=params).json()
        self.assertTrue(all(row["week_end"] <= params["as_of"] for row in data["history"]))
        self.assertTrue(all(row["week_start"] > params["as_of"] for row in data["forecasts"]))
        self.assertEqual(len(data["forecasts"]), 4)
        budget = client.get("/api/ml/budget-alerts", params=params).json()
        self.assertEqual(data["budget"]["projected_expenses_inr"], budget["projected_expenses_inr"])
        self.assertEqual(Decimal(data["forecast_total_inr"]),
                         sum(Decimal(str(row["forecast_inr"])) for row in data["forecasts"]))

    def test_company_totals_and_local_interpretation(self):
        client = TestClient(main.app)
        scope = main.get_ml_service()
        cutoff = date(2026, 11, 15)
        result = client.get("/api/demo/forecast-dashboard", params={"as_of": cutoff}).json()
        expected = sum(row["forecast_inr"] for dept in scope.demo_ledger().departments
                       for row in scope.demo_forecast(dept, cutoff))
        self.assertAlmostEqual(float(result["forecast_total_inr"]), expected, delta=.02)
        with patch("forecast_dashboard.groq_client", return_value=(None, None)):
            text = client.get("/api/demo/forecast-dashboard", params={"as_of": cutoff, "narrative": True}).json()
        self.assertEqual(text["provider"], "local")
        self.assertEqual(client.get("/api/demo/forecast-dashboard?as_of=2025-01-15").status_code,422)
