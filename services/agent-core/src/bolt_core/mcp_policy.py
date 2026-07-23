"""MCP tool risk policy and untrusted output sanitization."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
from typing import Any

from bolt_core.evidence_redactor import redact
from bolt_core.mcp_registry import McpServerConfig


class McpToolPolicyError(ValueError):
    pass


@dataclass(frozen=True)
class McpToolDecision:
    allowed: bool
    risk: str
    reason: str


_DANGEROUS_TOOL_WORDS = (
    "delete",
    "download",
    "exec",
    "publish",
    "push",
    "release",
    "rm",
    "shell",
    "spawn",
    "upload",
    "write",
)
_SECRET_ASSIGNMENT = re.compile(
    r"\b(api[_-]?key|authorization|cookie|password|private[_-]?key|secret|token)\s*[:=]\s*\S+",
    re.IGNORECASE,
)


class McpToolPolicy:
    def __init__(
        self,
        max_output_chars: int = 64_000,
        max_argument_depth: int = 16,
        max_argument_nodes: int = 4_096,
    ) -> None:
        self._max_output_chars = max_output_chars
        self._max_argument_depth = max_argument_depth
        self._max_argument_nodes = max_argument_nodes

    def authorize(self, server: McpServerConfig, tool_name: str, arguments: dict[str, Any]) -> McpToolDecision:
        if tool_name not in server.allowed_tools:
            raise McpToolPolicyError("MCP tool is not allowed by server declaration")
        _validate_arguments(arguments, self._max_argument_depth, self._max_argument_nodes)
        normalized = _normalize_tool_name(tool_name)
        if any(word in normalized for word in _DANGEROUS_TOOL_WORDS):
            return McpToolDecision(False, "forbidden", "dangerous MCP tool requires explicit product support")
        return McpToolDecision(True, "read", "declared read-only MCP tool")

    def sanitize_output(self, output: Any) -> str:
        text = output if isinstance(output, str) else json.dumps(output, ensure_ascii=False, sort_keys=True)
        text = _SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}=[REDACTED]", redact(text))
        if len(text) > self._max_output_chars:
            text = text[: self._max_output_chars] + "[truncated]"
        return text


def _normalize_tool_name(value: str) -> str:
    return "".join(char for char in value.casefold() if char.isalnum() or char == "_")


def _validate_arguments(value: Any, max_depth: int, max_nodes: int) -> None:
    """Bound untrusted JSON-shaped tool arguments before they reach an MCP server."""
    pending = [(value, 1)]
    nodes = 0
    while pending:
        current, depth = pending.pop()
        nodes += 1
        if depth > max_depth or nodes > max_nodes:
            raise McpToolPolicyError("MCP arguments exceed policy limits")
        if isinstance(current, dict):
            if any(not isinstance(key, str) for key in current):
                raise McpToolPolicyError("MCP arguments must use JSON object keys")
            pending.extend((item, depth + 1) for item in current.values())
        elif isinstance(current, list):
            pending.extend((item, depth + 1) for item in current)
