"""Trusted MCP server registry.

Renderer-facing code may refer to server_id, but must not submit arbitrary
commands, URLs, or secret values.
"""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import ip_address
import re
from urllib.parse import urlsplit

from bolt_core.persistence.models import (
    validate_credential_reference,
    validate_http_url,
    validate_identifier,
)


class McpRegistryError(ValueError):
    pass


@dataclass(frozen=True)
class McpServerConfig:
    server_id: str
    transport: str
    command: str | None
    args: tuple[str, ...]
    cwd: str | None
    env_credential_refs: dict[str, str]
    url: str | None
    source: str
    version: str
    artifact_sha256: str
    scope: str
    allowed_tools: tuple[str, ...]


class McpRegistry:
    def __init__(self) -> None:
        self._servers: dict[str, McpServerConfig] = {}

    def register(self, config: McpServerConfig) -> None:
        _validate_config(config)
        if config.server_id in self._servers:
            raise McpRegistryError("server already registered")
        self._servers[config.server_id] = config

    def get(self, server_id: str) -> McpServerConfig:
        validate_identifier(server_id)
        return self._servers[server_id]

    def public_servers(self) -> list[dict[str, object]]:
        return [
            {
                "server_id": server.server_id,
                "transport": server.transport,
                "source": server.source,
                "version": server.version,
                "scope": server.scope,
                "allowed_tools": list(server.allowed_tools),
            }
            for server in sorted(self._servers.values(), key=lambda item: item.server_id)
        ]


def _validate_config(config: McpServerConfig) -> None:
    validate_identifier(config.server_id)
    if config.transport not in {"stdio", "streamable_http"}:
        raise McpRegistryError("invalid MCP transport")
    validate_identifier(config.source)
    validate_identifier(config.scope)
    if not config.version:
        raise McpRegistryError("invalid MCP version")
    if re.fullmatch(r"[0-9a-f]{64}", config.artifact_sha256) is None:
        raise McpRegistryError("MCP artifact hash is invalid")
    if not config.allowed_tools:
        raise McpRegistryError("MCP server must declare allowed tools")
    for tool in config.allowed_tools:
        validate_identifier(tool)
    for name, credential_ref in config.env_credential_refs.items():
        validate_identifier(name)
        try:
            validate_credential_reference(credential_ref)
        except ValueError as error:
            raise McpRegistryError("environment must use credential references") from error

    if config.transport == "stdio":
        _validate_stdio(config)
    else:
        _validate_streamable_http(config)


def _validate_stdio(config: McpServerConfig) -> None:
    if config.command not in {"python", "node", "uvx"}:
        raise McpRegistryError("stdio command is not trusted")
    if config.url is not None:
        raise McpRegistryError("stdio server must not include a URL")
    if config.cwd is not None and (":" in config.cwd or config.cwd.startswith(("/", "\\"))):
        raise McpRegistryError("stdio cwd must be workspace-relative")


def _validate_streamable_http(config: McpServerConfig) -> None:
    if config.command is not None or config.args or config.cwd is not None:
        raise McpRegistryError("HTTP MCP server must not include stdio command fields")
    if config.url is None:
        raise McpRegistryError("HTTP MCP server requires a URL")
    try:
        url = validate_http_url(config.url)
    except ValueError as error:
        raise McpRegistryError("invalid MCP network URL") from error
    parsed = urlsplit(url)
    if parsed.scheme != "https":
        raise McpRegistryError("MCP network URL must be https")
    host = parsed.hostname or ""
    if host in {"localhost", "localhost.localdomain"}:
        raise McpRegistryError("MCP network URL cannot target private network")
    try:
        address = ip_address(host)
    except ValueError:
        return
    if address.is_private or address.is_loopback or address.is_link_local or address.is_multicast:
        raise McpRegistryError("MCP network URL cannot target private network")
