from __future__ import annotations

from fastapi.testclient import TestClient

from bolt_core.app import create_app


def test_permission_audit_api_returns_harness_permission_chain(tmp_path):
    client = TestClient(create_app(project_dir=tmp_path))
    run = client.post("/harness/runs", json={"goal": "audit api"}).json()

    client.post(
        f"/harness/runs/{run['id']}/tool-requests",
        json={
            "tool": "terminal.spawn",
            "operation": "spawn",
            "payload": {"command": "echo token=SECRET_CANARY_AUDIT_API_123"},
        },
    )

    response = client.get("/permission-audit/events")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    event = payload["events"][0]
    assert event["runtime_id"] == run["id"]
    assert event["previous_hash"] == "GENESIS"
    assert "SECRET_CANARY_AUDIT_API_123" not in str(payload)
