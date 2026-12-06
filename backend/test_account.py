from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient
from postgrest import APIError

import main
import company


class AccountTests(unittest.TestCase):
    def test_missing_onboarding_function_is_distinguished_from_signup_failure(self):
        storage = MagicMock()
        storage.__enter__.return_value.rpc.return_value.execute.side_effect = APIError(
            {"message": "Missing function", "code": "PGRST202", "details": None, "hint": None})
        with (patch.object(company, "authenticated_user_id", return_value="verified-id"),
              patch.object(company, "user_storage", return_value=storage)):
            result = TestClient(main.app).get("/api/company/account", headers={"Authorization": "Bearer verified"})
        self.assertEqual(result.status_code, 503)
        self.assertIn("Sign-in succeeded", result.json()["detail"])

    def test_verified_account_returns_its_memberships_even_when_finance_is_locked(self):
        storage = MagicMock()
        profile = {"user_id": "verified-id", "full_name": "Fixture owner", "email": "fixture@example.invalid",
                   "organizations": [{"id": "fixture-org", "name": "Example", "role": "owner"}]}
        storage.__enter__.return_value.rpc.return_value.execute.return_value = SimpleNamespace(data=profile)
        with (patch.object(company, "authenticated_user_id", return_value="verified-id") as verify,
              patch.object(company, "user_storage", return_value=storage) as open_db,
              patch.object(company, "real_data_enabled", return_value=False)):
            result = TestClient(main.app).get("/api/company/account", headers={"Authorization": "Bearer verified"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json(), {**profile, "real_data_enabled": False})
        verify.assert_called_once_with("Bearer verified")
        open_db.assert_called_once_with("verified")
        storage.__enter__.return_value.rpc.assert_called_once_with("finx_account", {})

    def test_no_provisioning_without_a_verified_identity(self):
        with (patch.object(company, "authenticated_user_id", side_effect=HTTPException(401, "Invalid token")),
              patch.object(company, "user_storage") as open_db):
            result = TestClient(main.app).get("/api/company/account")
        self.assertEqual(result.status_code, 401)
        open_db.assert_not_called()
