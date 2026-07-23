from __future__ import annotations

from hashlib import sha256
from pathlib import Path

import pytest

from bolt_core.mcp_client_manager import McpClientManager
from bolt_core.mcp_policy import McpToolPolicyError
from bolt_core.mcp_registry import McpRegistry, McpServerConfig


def _install_fixture(workspace: Path) -> str:
    source = Path(__file__).parent / "fixtures" / "fake_mcp_server.py"
    target_dir = workspace / "tools" / "mcp"
    target_dir.mkdir(parents=True)
    target = target_dir / "fake_mcp_server.py"
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return sha256(target.read_bytes()).hexdigest()


def _manager(workspace: Path, *, allowed_tools: tuple[str, ...]) -> McpClientManager:
    digest = _install_fixture(workspace)
    registry = McpRegistry()
    registry.register(McpServerConfig(
        server_id="fixture_mcp",
        transport="stdio",
        command="python",
        args=("-u", "fake_mcp_server.py"),
        cwd="tools/mcp",
        env_credential_refs={},
        url=None,
        source="fixture",
        version="1.0.0",
        artifact_sha256=digest,
        scope="workspace",
        allowed_tools=allowed_tools,
    ))
    return McpClientManager(registry, workspace=workspace, timeout_seconds=5)


def test_managed_stdio_mcp_server_runs_from_workspace_artifact(tmp_path):
    manager = _manager(tmp_path, allowed_tools=("read_fixture",))

    result = manager.call_tool("fixture_mcp", "read_fixture", {"path": "README.md"})

    assert result["allowed"] is True
    assert result["server_id"] == "fixture_mcp"
    assert result["server_identity"].startswith("fixture_mcp:")
    assert "fixture:README.md" in result["output"]


def test_managed_stdio_mcp_server_uses_minimal_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("MCP_PARENT_CANARY", "must-not-reach-mcp")
    manager = _manager(tmp_path, allowed_tools=("read_parent_canary",))

    result = manager.call_tool("fixture_mcp", "read_parent_canary", {})

    assert "missing" in result["output"]
    assert "must-not-reach-mcp" not in result["output"]


def test_managed_stdio_mcp_rejects_server_tool_added_after_registry(tmp_path):
    manager = _manager(tmp_path, allowed_tools=("read_fixture",))

    with pytest.raises(McpToolPolicyError, match="not allowed"):
        manager.call_tool("fixture_mcp", "unapproved_fixture_action", {})
