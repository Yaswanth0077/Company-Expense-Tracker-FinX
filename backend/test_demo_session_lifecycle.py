from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

import demo_session
import main


class DemoSessionLifecycleTests(TestCase):
    def test_restart_rejects_old_tokens_and_fresh_session_loads_baseline(self):
        client = TestClient(main.app)
        with patch.object(demo_session, "SESSIONS", {}):
            old = client.post("/api/demo/session").json()["token"]
        with patch.object(demo_session, "SESSIONS", {}):
            old_headers = {"X-FinX-Demo-Session": old}
            for path in ("/api/demo/config", "/api/ml/anomalies?department=Engineering&month=2026-11"):
                response = client.get(path, headers=old_headers)
                self.assertEqual(response.status_code, 410)
                self.assertEqual(response.json()["code"], "demo_session_expired")
            new = client.post("/api/demo/session").json()["token"]
            self.assertNotEqual(new, old)
            response = client.get("/api/demo/overview?month=2026-11", headers={"X-FinX-Demo-Session": new})
            self.assertEqual(response.json()["summary"]["total_expenses"], "6500674.53")

    def test_refresh_does_not_extend_session_expiry(self):
        client = TestClient(main.app)
        with patch.object(demo_session, "SESSIONS", {}), patch.object(demo_session, "monotonic") as clock:
            clock.return_value = 100
            session = client.post("/api/demo/session").json()
            headers = {"X-FinX-Demo-Session": session["token"]}
            clock.return_value = 100 + session["expires_in_seconds"] - 1
            self.assertEqual(client.get("/api/demo/config", headers=headers).status_code, 200)
            clock.return_value += 1
            self.assertEqual(client.get("/api/demo/config", headers=headers).status_code, 410)
