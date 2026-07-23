"""Policy-gated MCP client manager.

The manager never trusts renderer-supplied commands or URLs. It resolves a
server_id through McpRegistry, authorizes the declared tool through
McpToolPolicy, invokes a pre-registered client callable, and sanitizes the
untrusted result before returning it to callers.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from hashlib import sha256
import httpx
import os
from pathlib import Path
import sys
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from bolt_core.mcp_policy import McpToolPolicy
from bolt_core.mcp_policy import McpToolPolicyError
from bolt_core.mcp_registry import McpRegistry, McpServerConfig

McpClientCallable = Callable[[str, dict[str, Any]], Any]


class McpClientManager:
    def __init__(
        self,
        registry: McpRegistry,
        policy: McpToolPolicy | None = None,
        *,
        workspace: str | Path | None = None,
        credential_store=None,
        timeout_seconds: float = 10,
    ) -> None:
        self._registry = registry
        self._policy = policy or McpToolPolicy()
        self._clients: dict[str, McpClientCallable] = {}
        self._workspace = Path(workspace).resolve() if workspace is not None else None
        self._credential_store = credential_store
        self._timeout_seconds = timeout_seconds

    def register_client(self, server_id: str, client: McpClientCallable) -> None:
        self._registry.get(server_id)
        self._clients[server_id] = client

    def public_servers(self) -> list[dict[str, object]]:
        return self._registry.public_servers()

    def call_tool(self, server_id: str, tool_name: str, arguments: dict[str, Any]) -> dict:
        server = self._registry.get(server_id)
        decision = self._policy.authorize(server, tool_name, arguments)
        if not decision.allowed:
            return {
                "server_id": server_id,
                "tool": tool_name,
                "allowed": False,
                "risk": decision.risk,
                "reason": decision.reason,
                "output": "",
            }
        client = self._clients.get(server_id)
        raw_output = (
            client(tool_name, dict(arguments))
            if client is not None
            else self._call_managed_server(server, tool_name, arguments)
        )
        return {
            "server_id": server_id,
            "server_identity": f"{server_id}:{server.artifact_sha256}",
            "tool": tool_name,
            "allowed": True,
            "risk": decision.risk,
            "reason": decision.reason,
            "output": self._policy.sanitize_output(raw_output),
        }

    def _call_managed_server(
        self, server: McpServerConfig, tool_name: str, arguments: dict[str, Any],
    ) -> Any:
        if server.transport not in {"stdio", "streamable_http"}:
            raise McpToolPolicyError("managed transport is not configured")
        if self._workspace is None:
            raise McpToolPolicyError("managed MCP client requires a workspace")
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            try:
                operation = (
                    self._call_stdio(server, tool_name, arguments)
                    if server.transport == "stdio"
                    else self._call_streamable_http(server, tool_name, arguments)
                )
                return asyncio.run(operation)
            except BaseExceptionGroup as error:
                policy_error = _nested_policy_error(error)
                if policy_error is not None:
                    raise policy_error from None
                raise McpToolPolicyError("MCP transport failed") from None
            except (OSError, asyncio.TimeoutError, httpx.HTTPError):
                raise McpToolPolicyError("MCP transport failed") from None
        raise McpToolPolicyError("managed MCP calls require a worker thread")

    async def _call_stdio(
        self, server: McpServerConfig, tool_name: str, arguments: dict[str, Any],
    ) -> Any:
        cwd = self._stdio_cwd(server.cwd)
        self._verify_stdio_artifact(server, cwd)
        parameters = StdioServerParameters(
            command=self._stdio_command(server.command),
            args=list(server.args),
            cwd=cwd,
            env=self._stdio_environment(server),
        )
        async with stdio_client(parameters) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await self._await(session.initialize())
                tools = await self._await(session.list_tools())
                if tool_name not in {tool.name for tool in tools.tools}:
                    raise McpToolPolicyError("MCP tool is not exposed by the server")
                result = await self._await(session.call_tool(tool_name, arguments))
                return result.model_dump(mode="json")

    async def _call_streamable_http(
        self, server: McpServerConfig, tool_name: str, arguments: dict[str, Any],
    ) -> Any:
        if server.url is None:
            raise McpToolPolicyError("MCP HTTP URL is unavailable")
        if server.env_credential_refs:
            raise McpToolPolicyError("HTTP MCP credential references are not configured")
        async with _core_http_client(timeout=httpx.Timeout(self._timeout_seconds)) as http_client:
            async with streamable_http_client(
                server.url, http_client=http_client,
            ) as (read_stream, write_stream, _session_id):
                async with ClientSession(read_stream, write_stream) as session:
                    await self._await(session.initialize())
                    tools = await self._await(session.list_tools())
                    if tool_name not in {tool.name for tool in tools.tools}:
                        raise McpToolPolicyError("MCP tool is not exposed by the server")
                    result = await self._await(session.call_tool(tool_name, arguments))
                    return result.model_dump(mode="json")

    async def _await(self, operation):
        return await asyncio.wait_for(operation, timeout=self._timeout_seconds)

    def _stdio_command(self, command: str | None) -> str:
        if command != "python":
            raise McpToolPolicyError("stdio command is not provisioned")
        return sys.executable

    def _stdio_cwd(self, configured_cwd: str | None) -> Path:
        assert self._workspace is not None
        candidate = (self._workspace / (configured_cwd or ".")).resolve()
        try:
            candidate.relative_to(self._workspace)
        except ValueError as error:
            raise McpToolPolicyError("MCP cwd escapes the workspace") from error
        return candidate

    def _verify_stdio_artifact(self, server: McpServerConfig, cwd: Path) -> None:
        script = next((arg for arg in server.args if arg.casefold().endswith(".py")), None)
        if script is None or Path(script).is_absolute():
            raise McpToolPolicyError("stdio server script is not controlled")
        artifact = (cwd / script).resolve()
        try:
            artifact.relative_to(cwd)
        except ValueError as error:
            raise McpToolPolicyError("stdio server script escapes configured cwd") from error
        try:
            digest = sha256(artifact.read_bytes()).hexdigest()
        except OSError as error:
            raise McpToolPolicyError("stdio server artifact is unavailable") from error
        if digest != server.artifact_sha256:
            raise McpToolPolicyError("stdio server artifact hash does not match")

    def _stdio_environment(self, server: McpServerConfig) -> dict[str, str]:
        environment = _minimal_stdio_environment()
        if server.env_credential_refs and self._credential_store is None:
            raise McpToolPolicyError("MCP credential references are not configured")
        for name, credential_id in server.env_credential_refs.items():
            secret = self._credential_store.load(credential_id)
            if not secret:
                raise McpToolPolicyError("MCP credential reference is unavailable")
            environment[name] = secret
        return environment


def _minimal_stdio_environment() -> dict[str, str]:
    return {
        key: value
        for key in ("COMSPEC", "SYSTEMROOT", "TEMP", "TMP", "WINDIR")
        if (value := os.environ.get(key)) is not None
    }


def _core_http_client(
    headers: dict[str, str] | None = None,
    timeout: httpx.Timeout | None = None,
    auth: httpx.Auth | None = None,
) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers=headers,
        timeout=timeout,
        auth=auth,
        follow_redirects=False,
        trust_env=False,
    )


def _nested_policy_error(error: BaseExceptionGroup) -> McpToolPolicyError | None:
    for nested in error.exceptions:
        if isinstance(nested, McpToolPolicyError):
            return nested
        if isinstance(nested, BaseExceptionGroup):
            found = _nested_policy_error(nested)
            if found is not None:
                return found
    return None
