"""Core-owned MCP tool endpoint.

The endpoint identifies a pre-registered server and tool only.  It deliberately
accepts no command, URL, environment, or credential configuration from callers.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from bolt_core.mcp_client_manager import McpClientManager
from bolt_core.mcp_policy import McpToolPolicyError
from bolt_core.persistence.errors import RuntimeSessionActionError


def create_mcp_router(manager: McpClientManager, harness=None) -> APIRouter:
    router = APIRouter(tags=["mcp"])

    @router.get("/mcp/servers")
    def list_servers() -> dict:
        servers = manager.public_servers()
        return {"servers": servers, "total": len(servers)}

    @router.post("/mcp/servers/{server_id}/tools/{tool_name}")
    def legacy_call_tool(server_id: str, tool_name: str, payload: dict[str, Any]) -> dict:
        raise HTTPException(status_code=410, detail="use run-scoped MCP API")

    @router.post("/harness/runs/{run_id}/mcp/servers/{server_id}/tools/{tool_name}")
    def call_tool(run_id: str, server_id: str, tool_name: str, payload: dict[str, Any]) -> dict:
        arguments = _arguments(payload)
        _assert_run_can_call_mcp(harness, run_id)
        try:
            result = manager.call_tool(server_id, tool_name, arguments)
        except KeyError as error:
            raise HTTPException(status_code=404, detail="MCP server is not registered") from error
        except McpToolPolicyError as error:
            raise HTTPException(status_code=403, detail=str(error)) from error
        _audit_mcp_call(harness, run_id, server_id, tool_name, arguments)
        return result

    return router


def _arguments(payload: dict[str, Any]) -> dict[str, Any]:
    arguments = payload.get("arguments", {})
    if not isinstance(arguments, dict):
        raise HTTPException(status_code=422, detail="mcp arguments must be an object")
    return arguments


def _assert_run_can_call_mcp(harness, run_id: str) -> None:
    if harness is None or run_id not in harness.runs:
        raise HTTPException(status_code=404, detail="run_not_found")
    try:
        harness._run(run_id)
        if harness.persistence is not None:
            from bolt_core.persistence.runtime_harness import assert_run_open
            assert_run_open(harness, run_id)
    except RuntimeSessionActionError as error:
        raise HTTPException(status_code=409, detail="runtime session is closed") from error


def _audit_mcp_call(
    harness, run_id: str, server_id: str, tool_name: str, arguments: dict[str, Any],
) -> None:
    if harness is None:
        return
    harness.permission_audit_log.append(
        runtime_id=run_id,
        subject=f"mcp.{server_id}.{tool_name}",
        risk="mcp",
        decision="executed",
        payload={"server_id": server_id, "tool": tool_name, "argument_keys": sorted(arguments)},
    )
