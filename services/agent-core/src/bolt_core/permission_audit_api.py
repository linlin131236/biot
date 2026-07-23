"""Read-only permission audit API."""

from __future__ import annotations

from fastapi import APIRouter

from bolt_core.permission_audit_log import PermissionAuditLog


def create_permission_audit_router(audit_log: PermissionAuditLog) -> APIRouter:
    router = APIRouter(prefix="/permission-audit", tags=["permission-audit"])

    @router.get("/events")
    def events() -> dict:
        records = [event.to_dict() for event in audit_log.events()]
        return {"events": records, "total": len(records)}

    return router
