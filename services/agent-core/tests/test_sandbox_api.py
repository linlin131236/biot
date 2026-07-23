from __future__ import annotations

from fastapi.testclient import TestClient

from bolt_core.app import create_app
from bolt_core.sandbox_policy import SandboxCapabilities


def test_sandbox_status_api_defaults_workspace_write_to_blocked(tmp_path):
    client = TestClient(create_app(project_dir=tmp_path))

    response = client.get("/sandbox/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["workspace_write"]["allowed"] is False
    assert payload["workspace_write"]["mode"] == "read_only"
    assert "restricted_token" in payload["workspace_write"]["reason"]


def test_sandbox_status_api_reports_workspace_write_when_all_boundaries_present(tmp_path):
    client = TestClient(create_app(
        project_dir=tmp_path,
        sandbox_capabilities=SandboxCapabilities(
            restricted_token=True,
            job_object=True,
            workspace_acl=True,
            isolated_home_temp=True,
            child_process_containment=True,
        ),
    ))

    response = client.get("/sandbox/status")

    assert response.status_code == 200
    assert response.json()["workspace_write"]["allowed"] is True
