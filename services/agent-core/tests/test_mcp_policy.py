from __future__ import annotations

import pytest

from bolt_core.mcp_policy import McpToolPolicy, McpToolPolicyError
from bolt_core.mcp_registry import McpServerConfig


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


def test_mcp_policy_rejects_tool_not_declared_by_server():
    policy = McpToolPolicy()

    with pytest.raises(McpToolPolicyError, match="not allowed"):
        policy.authorize(_server(), "write_file", {})


def test_mcp_policy_marks_dangerous_tool_names_forbidden_even_if_declared():
    policy = McpToolPolicy()

    decision = policy.authorize(_server(("shell_exec",)), "shell_exec", {})

    assert decision.allowed is False
    assert decision.risk == "forbidden"


def test_mcp_policy_rejects_recursively_nested_tool_arguments():
    policy = McpToolPolicy(max_argument_depth=3)
    nested = {"a": {"b": {"c": {"d": "payload"}}}}

    with pytest.raises(McpToolPolicyError, match="arguments exceed policy limits"):
        policy.authorize(_server(), "read_file", nested)


def test_mcp_policy_sanitizes_untrusted_output_with_size_bound():
    policy = McpToolPolicy(max_output_chars=32)

    safe = policy.sanitize_output({"text": "token=SECRET_CANARY_MCP_1234567890 " + "x" * 100})

    assert "SECRET_CANARY_MCP_1234567890" not in safe
    assert "[REDACTED]" in safe
    assert "[truncated]" in safe
    assert len(safe) <= 64
