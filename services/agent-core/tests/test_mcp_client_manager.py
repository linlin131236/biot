from __future__ import annotations

import pytest

from bolt_core.mcp_client_manager import McpClientManager
from bolt_core.mcp_policy import McpToolPolicyError
from bolt_core.mcp_registry import McpRegistry, McpServerConfig


def _server(allowed_tools=("read_file",)) -> McpServerConfig:
    return McpServerConfig(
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
        allowed_tools=tuple(allowed_tools),
    )


def test_mcp_manager_calls_registered_tool_and_sanitizes_output():
    registry = McpRegistry()
    registry.register(_server())
    manager = McpClientManager(registry)
    manager.register_client("server_123", lambda tool, arguments: {"text": "token=SECRET_MCP_MANAGER_123456"})

    result = manager.call_tool("server_123", "read_file", {"path": "README.md"})

    assert result["server_id"] == "server_123"
    assert result["tool"] == "read_file"
    assert result["risk"] == "read"
    assert "SECRET_MCP_MANAGER_123456" not in result["output"]
    assert "[REDACTED]" in result["output"]


def test_mcp_manager_rejects_unregistered_client_and_undeclared_tool():
    registry = McpRegistry()
    registry.register(_server())
    manager = McpClientManager(registry)

    with pytest.raises(McpToolPolicyError, match="not allowed"):
        manager.call_tool("server_123", "write_file", {})

    with pytest.raises(KeyError):
        manager.call_tool("missing_server", "read_file", {})
