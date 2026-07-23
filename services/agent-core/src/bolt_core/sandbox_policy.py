"""Fail-closed execution-mode decisions for Windows workspace sandboxes."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SandboxCapabilities:
    restricted_token: bool
    job_object: bool
    workspace_acl: bool
    isolated_home_temp: bool
    child_process_containment: bool


@dataclass(frozen=True)
class SandboxDecision:
    requested_mode: str
    mode: str
    allowed: bool
    reason: str


class SandboxPolicy:
    def __init__(self, capabilities: SandboxCapabilities) -> None:
        self._capabilities = capabilities

    def decide(self, requested_mode: str, *, explicit_full_access: bool = False) -> SandboxDecision:
        if requested_mode == "read_only":
            return SandboxDecision(requested_mode, "read_only", True, "read_only")
        if requested_mode == "workspace_write":
            missing = self._missing_workspace_write_boundaries()
            if missing:
                return SandboxDecision(
                    requested_mode,
                    "read_only",
                    False,
                    "workspace_write blocked: missing " + ",".join(missing),
                )
            return SandboxDecision(requested_mode, "workspace_write", True, "workspace_write")
        if requested_mode == "full_access":
            if not explicit_full_access:
                return SandboxDecision(
                    requested_mode, "read_only", False, "full_access requires explicit grant",
                )
            return SandboxDecision(requested_mode, "full_access", True, "full_access")
        return SandboxDecision(requested_mode, "read_only", False, "unknown sandbox mode")

    def _missing_workspace_write_boundaries(self) -> list[str]:
        capabilities = self._capabilities
        missing: list[str] = []
        for field in (
            "restricted_token",
            "job_object",
            "workspace_acl",
            "isolated_home_temp",
            "child_process_containment",
        ):
            if not getattr(capabilities, field):
                missing.append(field)
        return missing
