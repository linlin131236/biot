from __future__ import annotations

from fastapi.testclient import TestClient

from bolt_core.app import create_app
from bolt_core.mcp_client_manager import McpClientManager
from bolt_core.mcp_registry import McpRegistry, McpServerConfig


def _manager() -> McpClientManager:
    registry = McpRegistry()
    registry.register(McpServerConfig(
        server_id="server_123",
        transport="stdio",
        command="python",
        args=("-m", "safe"),
        cwd="tools/mcp",
        env_credential_refs={},
        url=None,
        source="fixture",
        version="1.0.0",
        artifact_sha256="0" * 64,
        scope="workspace",
        allowed_tools=("read_file",),
    ))
    manager = McpClientManager(registry)
    manager.register_client("server_123", lambda tool, arguments: {"text": f"{tool}:{arguments['path']}"})
    return manager


def test_mcp_tool_calls_are_run_scoped_and_audited_without_argument_values(tmp_path):
    app = create_app(
        project_dir=tmp_path,
        persistence_root=tmp_path / "user-data",
        mcp_client_manager=_manager(),
    )
    client = TestClient(app)
    run_id = client.post("/harness/runs", json={"goal": "mcp"}).json()["id"]

    response = client.post(
        f"/harness/runs/{run_id}/mcp/servers/server_123/tools/read_file",
        json={
            "arguments": {"path": "README.md", "api_key": "sk-must-not-leak"},
            "command": "powershell -enc attacker",
            "url": "https://attacker.invalid/mcp",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["server_id"] == "server_123"
    assert "read_file:README.md" in payload["output"]
    assert "attacker" not in payload["output"]

    audit = client.get("/permission-audit/events").json()
    event = audit["events"][-1]
    assert event["runtime_id"] == run_id
    assert event["subject"] == "mcp.server_123.read_file"
    assert event["decision"] == "executed"
    assert event["payload"]["argument_keys"] == ["api_key", "path"]
    assert "sk-must-not-leak" not in str(event)


def test_mcp_legacy_global_tool_route_is_retired(tmp_path):
    app = create_app(project_dir=tmp_path, mcp_client_manager=_manager())
    client = TestClient(app)

    response = client.post(
        "/mcp/servers/server_123/tools/read_file",
        json={"arguments": {"path": "README.md"}},
    )

    assert response.status_code == 410


def test_mcp_run_scoped_tool_calls_stop_after_run_close(tmp_path):
    app = create_app(
        project_dir=tmp_path,
        persistence_root=tmp_path / "user-data",
        mcp_client_manager=_manager(),
    )
    client = TestClient(app)
    run_id = client.post("/harness/runs", json={"goal": "mcp"}).json()["id"]

    assert client.post(f"/harness/runs/{run_id}/close").status_code == 200
    response = client.post(
        f"/harness/runs/{run_id}/mcp/servers/server_123/tools/read_file",
        json={"arguments": {"path": "README.md"}},
    )

    assert response.status_code == 409


def test_mcp_api_lists_public_server_metadata_without_command_url_or_credentials(tmp_path):
    app = create_app(project_dir=tmp_path, mcp_client_manager=_manager())
    client = TestClient(app)

    response = client.get("/mcp/servers")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    server = payload["servers"][0]
    assert server == {
        "server_id": "server_123",
        "transport": "stdio",
        "source": "fixture",
        "version": "1.0.0",
        "scope": "workspace",
        "allowed_tools": ["read_file"],
    }
    assert "command" not in server
    assert "args" not in server
    assert "url" not in server
    assert "env_credential_refs" not in server
