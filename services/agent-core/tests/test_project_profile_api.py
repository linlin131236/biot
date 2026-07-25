from urllib.parse import quote

from fastapi.testclient import TestClient

from bolt_core.app import create_app


def test_profile_endpoint_uses_the_core_bound_workspace_and_ignores_client_workspace_query(tmp_path):
    workspace = tmp_path / "selected-project"
    workspace.mkdir()
    (workspace / "package.json").write_text('{"name":"selected-project"}', encoding="utf-8")
    outside = tmp_path / "outside-project"
    outside.mkdir()

    client = TestClient(create_app(project_dir=workspace))

    response = client.get(f"/project/profile?workspace={quote(str(outside))}")

    assert response.status_code == 200
    body = response.json()
    assert body["project_name"] == "selected-project"
    assert body["workspace_path"] == str(workspace.resolve())
