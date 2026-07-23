from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest

from bolt_core.credential_store import InMemoryCredentialStore
from bolt_core.mcp_client_manager import McpClientManager
from bolt_core.mcp_policy import McpToolPolicyError
from bolt_core.mcp_registry import McpRegistry, McpServerConfig


def _server(
    *,
    allowed_tools: tuple[str, ...] = ("read_fixture",),
    env_credential_refs: dict[str, str] | None = None,
    artifact_sha256: str | None = None,
) -> McpServerConfig:
    fixture = Path(__file__).parent / "fixtures" / "fake_mcp_server.py"
    return McpServerConfig(
        server_id="fixture_mcp",
        transport="stdio",
        command="python",
        args=("-u", "fake_mcp_server.py"),
        cwd="tests/fixtures",
        env_credential_refs=env_credential_refs or {},
        url=None,
        source="fixture",
        version="1.0.0",
        artifact_sha256=artifact_sha256 or sha256(fixture.read_bytes()).hexdigest(),
        scope="workspace",
        allowed_tools=allowed_tools,
    )


def _manager() -> McpClientManager:
    registry = McpRegistry()
    registry.register(_server())
    workspace = Path(__file__).resolve().parents[1]
    return McpClientManager(registry, workspace=workspace)


def test_managed_stdio_client_lists_and_calls_only_declared_tool():
    result = _manager().call_tool("fixture_mcp", "read_fixture", {"path": "README.md"})

    assert result["allowed"] is True
    assert "fixture:README.md" in result["output"]


def test_managed_stdio_client_rejects_declared_tool_missing_from_server():
    registry = McpRegistry()
    registry.register(_server(allowed_tools=("missing_tool",)))
    workspace = Path(__file__).resolve().parents[1]
    manager = McpClientManager(registry, workspace=workspace)

    with pytest.raises(McpToolPolicyError, match="not exposed"):
        manager.call_tool("fixture_mcp", "missing_tool", {})


def test_managed_stdio_client_rejects_tampered_server_artifact():
    registry = McpRegistry()
    registry.register(_server(artifact_sha256="0" * 64))
    manager = McpClientManager(registry, workspace=Path(__file__).resolve().parents[1])

    with pytest.raises(McpToolPolicyError, match="artifact hash"):
        manager.call_tool("fixture_mcp", "read_fixture", {"path": "README.md"})


def test_managed_stdio_client_does_not_inherit_parent_secret(monkeypatch):
    canary = "MCP_PARENT_SECRET_8F0B8195"
    monkeypatch.setenv("MCP_PARENT_CANARY", canary)
    registry = McpRegistry()
    registry.register(_server(allowed_tools=("read_parent_canary",)))
    manager = McpClientManager(registry, workspace=Path(__file__).resolve().parents[1])

    result = manager.call_tool("fixture_mcp", "read_parent_canary", {})

    assert "missing" in result["output"]
    assert canary not in result["output"]


def test_managed_stdio_client_resolves_declared_credential_without_returning_secret():
    canary = "MCP_DECLARED_SECRET_2E3B7D7A"
    registry = McpRegistry()
    registry.register(_server(
        allowed_tools=("read_declared_credential",),
        env_credential_refs={"MCP_FIXTURE_SECRET": "cred_fixture"},
    ))
    manager = McpClientManager(
        registry,
        workspace=Path(__file__).resolve().parents[1],
        credential_store=InMemoryCredentialStore({"cred_fixture": canary}),
    )

    result = manager.call_tool("fixture_mcp", "read_declared_credential", {})

    assert canary not in result["output"]
    assert "[REDACTED]" in result["output"]
