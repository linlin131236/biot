from __future__ import annotations

import pytest

from bolt_core.mcp_registry import McpRegistry, McpRegistryError, McpServerConfig


def _stdio_config(**overrides) -> McpServerConfig:
    values = {
        "server_id": "server_123",
        "transport": "stdio",
        "command": "python",
        "args": ("-m", "bolt_core.tests.fake_mcp"),
        "cwd": "tools/mcp",
        "env_credential_refs": {"GITHUB_TOKEN": "cred_github_readonly"},
        "url": None,
        "source": "bundled-fixture",
        "version": "1.0.0",
        "artifact_sha256": "0" * 64,
        "scope": "workspace",
        "allowed_tools": ("read_file",),
    }
    values.update(overrides)
    return McpServerConfig(**values)


def test_registry_accepts_trusted_stdio_server_without_secret_values():
    registry = McpRegistry()

    registry.register(_stdio_config())

    loaded = registry.get("server_123")
    assert loaded.server_id == "server_123"
    assert loaded.env_credential_refs == {"GITHUB_TOKEN": "cred_github_readonly"}


def test_registry_rejects_env_secret_values():
    registry = McpRegistry()

    with pytest.raises(McpRegistryError, match="credential"):
        registry.register(_stdio_config(env_credential_refs={"GITHUB_TOKEN": "ghp_SECRET1234567890"}))


def test_registry_rejects_renderer_style_arbitrary_command_path():
    registry = McpRegistry()

    with pytest.raises(McpRegistryError, match="command"):
        registry.register(_stdio_config(command="C:/Users/bi240/Downloads/run-anything.exe"))


def test_registry_rejects_private_streamable_http_url():
    registry = McpRegistry()

    with pytest.raises(McpRegistryError, match="network"):
        registry.register(
            _stdio_config(
                transport="streamable_http",
                command=None,
                args=(),
                cwd=None,
                url="http://127.0.0.1:8080/mcp",
            )
        )
