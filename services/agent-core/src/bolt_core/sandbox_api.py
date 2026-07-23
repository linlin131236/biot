"""Read-only sandbox status API."""

from __future__ import annotations

from fastapi import APIRouter

from bolt_core.sandbox_policy import SandboxCapabilities, SandboxDecision, SandboxPolicy


def create_sandbox_router(capabilities: SandboxCapabilities | None = None) -> APIRouter:
    router = APIRouter(prefix="/sandbox", tags=["sandbox"])
    caps = capabilities or SandboxCapabilities(
        restricted_token=False,
        job_object=False,
        workspace_acl=False,
        isolated_home_temp=False,
        child_process_containment=False,
    )
    policy = SandboxPolicy(caps)

    @router.get("/status")
    def status() -> dict:
        return {
            "capabilities": caps.__dict__,
            "read_only": _decision(policy.decide("read_only")),
            "workspace_write": _decision(policy.decide("workspace_write")),
            "full_access": _decision(policy.decide("full_access")),
        }

    return router


def _decision(decision: SandboxDecision) -> dict:
    return {
        "requested_mode": decision.requested_mode,
        "mode": decision.mode,
        "allowed": decision.allowed,
        "reason": decision.reason,
    }
