"""Company HTTP workflows with isolated, reopenable disk fixtures.

The adapter models the PostgREST operations needed by the routes. It does not
replace the staging PostgreSQL RLS checks.
"""

import json
import tempfile
import unittest
from contextlib import ExitStack
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

import main
import company


ORG = "1a164a10-3491-4a02-8f4a-ea51e231056d"
OTHER = "2d01e703-2a52-4af8-98de-a2ce2374133c"
DEPT = "82f20c84-0bc0-44b1-9228-774cb8ebd139"
HEADERS = {"Authorization": "Bearer synthetic-token", "X-FinX-Organization": ORG}


class FixtureStorage:
    def __init__(self, file):
        self.file = file

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def table(self, name):
        return FixtureQuery(self.file, name)


class FixtureQuery:
    def __init__(self, file, table):
        self.file, self.table = file, table
        self.filters, self.ordering = [], []
        self.operation, self.payload, self.conflict = "read", None, ()
        self.window = slice(None)
        self.ignore = False

    def select(self, _):
        return self

    def eq(self, field, value):
        self.filters.append(lambda row: row.get(field) == value)
        return self

    def gte(self, field, value):
        self.filters.append(lambda row: row[field] >= value)
        return self

    def lt(self, field, value):
        self.filters.append(lambda row: row[field] < value)
        return self

    def range(self, start, end):
        self.window = slice(start, end + 1)
        return self

    def limit(self, count):
        return self.range(0, count - 1)

    def order(self, field):
        self.ordering.append(field)
        return self

    def insert(self, payload):
        self.operation, self.payload = "insert", payload
        return self

    def delete(self):
        self.operation = "delete"
        return self

    def update(self, payload):
        self.operation, self.payload = "update", payload
        return self

    def upsert(self, payload, *, on_conflict, ignore_duplicates=False):
        self.operation, self.payload, self.conflict = "upsert", payload, on_conflict.split(",")
        self.ignore = ignore_duplicates
        return self

    def execute(self):
        state = json.loads(self.file.read_text(encoding="utf-8"))
        rows = state[self.table]
        matched = [row for row in rows if all(check(row) for check in self.filters)]
        if self.operation == "read":
            return SimpleNamespace(data=sorted(matched, key=lambda row: tuple(row[key] for key in self.ordering))[self.window])
        if self.operation == "update":
            for row in matched:
                row.update(self.payload)
        elif self.operation == "delete":
            state[self.table] = [row for row in rows if row not in matched]
        else:
            matched = []
            payloads = self.payload if isinstance(self.payload, list) else [self.payload]
            for payload in payloads:
                duplicate = next((row for row in rows if self.conflict and
                                  all(row.get(key) == payload[key] for key in self.conflict)), None)
                if duplicate is not None:
                    if not self.ignore:
                        duplicate.update(payload)
                        matched.append(duplicate)
                    continue
                row = {"id": str(uuid4()), **payload}
                rows.append(row)
                matched.append(row)
        self.file.write_text(json.dumps(state), encoding="utf-8")
        return SimpleNamespace(data=matched)


class CompanyWorkflowTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.file = Path(root) / "fixture.json"
        self.file.write_text(json.dumps({
            "organization_memberships": [{"organization_id": ORG, "user_id": "synthetic-manager", "role": "manager"}],
            "departments": [{"organization_id": ORG, "id": DEPT, "name": "Engineering"}],
            "transactions": [{"id": str(uuid4()), "organization_id": OTHER, "user_id": "someone-else",
                              "transaction_date": "2026-12-03", "type": "income", "amount": "999999"}],
            "company_budgets": [], "department_budgets": [],
        }), encoding="utf-8")
        self.enterContext(patch.object(company, "real_data_enabled", return_value=True))
        self.enterContext(patch.object(company, "authenticated_user_id", return_value="synthetic-manager"))
        self.enterContext(patch.object(company, "user_storage", side_effect=lambda _: FixtureStorage(self.file)))
        self.web = self.enterContext(ExitStack())
        self.client = self.web.enter_context(TestClient(main.app))

    def call(self, method, path, payload=None, status=200, headers=None):
        reply = self.client.request(method, "/api/company" + path, json=payload, headers=headers or HEADERS)
        self.assertEqual(reply.status_code, status, reply.text)
        return reply.json() if status != 204 else None

    def test_december_january_workflow_and_durable_reopen(self):
        self.assertEqual(self.call("GET", "/config")["departments"][0]["id"], DEPT)
        self.call("PUT", "/budgets", {"month": "2027-01", "allocated_budget": "1000"})
        self.call("PUT", "/budgets", {"month": "2027-01", "allocated_budget": "800", "department_id": DEPT})
        empty = self.call("GET", "/overview?month=2027-01")
        self.assertEqual(float(empty["summary"]["total_expenses"]), 0)
        self.assertEqual(float(empty["budgets"][0]["allocated_budget_inr"]), 1000)
        self.call("PUT", "/budgets", {"month": "2027-01", "allocated_budget": "1200"})
        transaction = self.call("POST", "/transactions", {
            "transaction_date": "2026-12-10", "type": "income", "amount": "5000", "department_id": DEPT,
        }, status=201)
        self.call("PUT", "/transactions/" + transaction["id"], {
            "transaction_date": "2026-12-10", "type": "income", "amount": "5100", "department_id": DEPT,
        })
        csv_content = ("transaction_date,type,amount,category,description,department,vendor\n"
                       "2026-12-11,expense,400,software,License,Engineering,Vendor A\n"
                       "2027-01-06,expense,900,software,Renewal,Engineering,Vendor B\n"
                       "2027-01-06,expense,900,software,Renewal,Engineering,Vendor B\n")
        preview = self.call("POST", "/import/preview", {"content": csv_content})
        self.assertEqual([row["status"] for row in preview["rows"]], ["ready", "ready", "duplicate"])
        self.call("POST", "/import/confirm", {"content": csv_content}, status=409)
        payload = {"content": csv_content, "confirmation": preview["confirmation"]}
        self.assertEqual(self.call("POST", "/import/confirm", payload), {"imported": 2, "duplicates": 1})
        self.assertEqual(self.call("POST", "/import/confirm", payload), {"imported": 0, "duplicates": 3})

        # Stop and restart the ASGI lifespan while leaving the disk fixture in place.
        self.web.close()
        self.client = self.web.enter_context(TestClient(main.app))
        december = self.call("GET", "/overview?month=2026-12")
        january = self.call("GET", "/overview?month=2027-01")
        self.assertEqual(float(december["summary"]["net_profit"]), 4700)
        self.assertEqual(float(january["summary"]["total_expenses"]), 900)
        self.assertEqual(float(january["budgets"][0]["allocated_budget_inr"]), 1200)
        self.assertEqual(january["budgets"][1]["status"], "Exceeded")
        self.assertEqual(float(self.call("GET", "/report?month=2026-12")["net_profit"]), 4700)
        answer = self.call("POST", "/analyst", {"month": "2026-12", "message": "Operating surplus"})
        self.assertIn("4,700.00", answer["response"])
        answer = self.call("POST", "/analyst", {"month": "2027-01", "message": "Budget status"})
        self.assertIn("1,200.00", answer["response"])
        scenario = self.call("POST", "/what-if", {"month": "2026-12", "extra_expense": 100})
        self.assertEqual(float(scenario["projected_profit"]), 4600)
        self.assertEqual(len(self.call("GET", "/transactions?month=2026-12")["transactions"]), 2)
        self.assertEqual(float(self.call("GET", "/overview?month=2026-12")["summary"]["net_profit"]), 4700)

    def test_invalid_import_and_foreign_organization_denied(self):
        csv_content = ("transaction_date,type,amount,category,description,department,vendor\n"
                       "2027-01-06,expense,-900,software,Renewal,Missing,Vendor B\n")
        preview = self.call("POST", "/import/preview", {"content": csv_content})
        self.assertEqual(preview["rows"][0]["status"], "invalid")
        self.call("POST", "/import/confirm", {"content": csv_content, "confirmation": preview["confirmation"]}, status=422)
        self.call("GET", "/overview?month=2026-12", status=403, headers={**HEADERS, "X-FinX-Organization": OTHER})
        with patch.object(company, "real_data_enabled", return_value=False):
            self.call("GET", "/overview?month=2026-12", status=403)
        state = json.loads(self.file.read_text(encoding="utf-8"))
        state["organization_memberships"][0]["role"] = "member"
        self.file.write_text(json.dumps(state), encoding="utf-8")
        self.call("PUT", "/budgets", {"month": "2027-01", "allocated_budget": "1000"}, status=403)

    def test_company_requires_allowlist_and_consent_before_groq_uses_new_records(self):
        import conversation
        from test_conversation import client_with, completion

        self.call("POST", "/transactions", {"transaction_date": "2027-01-15",
                  "type": "income", "amount": "4567.80", "description": "Private raw invoice"}, status=201)
        payload = {"month": "2027-01", "message": "Revenue"}
        for allowlist, consent in (("", True), (ORG, False)):
            with (patch.object(company, "setting", return_value=allowlist),
                  patch.object(conversation, "groq_client", side_effect=AssertionError("Unauthorized network call"))):
                answer = self.call("POST", "/analyst", {**payload, "allow_external": consent})
            self.assertEqual(answer["response_mode"], "local")
        provider = client_with(completion(name="financial_summary", arguments={"months": ["2027-01"]}),
                               completion("Here are the recorded results."))
        with (patch.object(company, "setting", return_value=ORG),
              patch.object(conversation, "groq_client", return_value=(provider, conversation.DEFAULT))):
            answer = self.call("POST", "/analyst", {**payload, "allow_external": True})
            self.call("POST", "/analyst", {**payload, "allow_external": True}, status=403,
                      headers={**HEADERS, "X-FinX-Organization": OTHER})
        self.assertEqual(answer["response_mode"], "groq")
        self.assertEqual(answer["tables"][0]["rows"][0][1], "4567.80")
        self.assertNotIn("Private raw invoice", str(provider.chat.completions.create.call_args_list))

    def test_company_predictions_use_updated_history_and_handle_sparse_data(self):
        class FixedDate(date):
            @classmethod
            def today(cls):
                return cls(2027, 1, 20)

        path = "/predictions?month=2027-01&department_id=" + DEPT
        with patch.object(company, "date", FixedDate):
            sparse = self.call("GET", path)
            self.assertIn("forecast_unavailable", sparse)
            self.assertIn("anomalies_unavailable", sparse)
            self.call("PUT", "/budgets", {"month": "2027-01", "allocated_budget": "1000", "department_id": DEPT})
            for index in range(13):
                self.call("POST", "/transactions", {
                    "transaction_date": (date(2026, 10, 5) + timedelta(weeks=index)).isoformat(),
                    "type": "expense", "amount": str(100 + index), "department_id": DEPT,
                    "category": "software", "vendor": "Fixture vendor",
                }, status=201)
            self.call("POST", "/transactions", {
                "transaction_date": "2027-01-18", "type": "expense", "amount": "925",
                "department_id": DEPT, "category": "software", "vendor": "Fixture vendor",
            }, status=201)
            result = self.call("GET", path)
        self.assertEqual(len(result["forecast"]), 4)
        self.assertEqual(result["budget_prediction"]["actual_to_date_inr"], 925.0)
        self.assertNotIn("anomalies_unavailable", result)
        self.assertIn("synthetic", result["limitation"])
