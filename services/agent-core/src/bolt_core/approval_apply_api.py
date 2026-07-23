"""Approval Apply API. Apply approved proposals after human verification."""
from pathlib import Path

from fastapi import APIRouter, HTTPException

from bolt_core.approval_apply import ApprovalApplyEngine
from bolt_core.gate_freeze_service import GateFrozenError, GateFreezeService, get_global_gate_freeze_service
from bolt_core.write_tool_proposal import WriteProposalStore


def create_approval_apply_router(
    store: WriteProposalStore | None = None,
    project_dir: str | Path = ".",
    gate_service: GateFreezeService | None = None,
    workspace_resolver=None,
) -> APIRouter:
    """创建批准应用 API 路由。"""
    if store is None:
        store = WriteProposalStore()
    engine = ApprovalApplyEngine(store=store, project_dir=str(project_dir))
    engines: dict[str, ApprovalApplyEngine] = {str(Path(project_dir).resolve()): engine}
    gate = gate_service or get_global_gate_freeze_service()

    router = APIRouter(tags=["tools"])

    @router.post("/tools/approval/apply")
    def apply_proposal(payload: dict) -> dict:
        """应用已批准的提案。必须通过所有安全检查。

        请求体: { "proposal_id": "...", "approval": { "actor": "human", "scope": "..." } }
        """
        proposal_id = str(payload.get("proposal_id", "")).strip()
        if not proposal_id:
            raise HTTPException(status_code=400, detail="proposal_id 不能为空")
        try:
            gate.assert_not_frozen()
        except GateFrozenError as exc:
            raise HTTPException(status_code=423, detail=f"Gate 已冻结：{exc}") from exc

        approval = payload.get("approval", {})
        if not isinstance(approval, dict):
            raise HTTPException(status_code=400, detail="approval 必须是一个对象")

        # actor 由服务端强制注入，不信任请求体自报，防止 agent/攻击者伪造 "user" 自批准。
        # 调用本路由已通过 local_api_auth 的 Bearer token 校验，故视为已鉴权的人类调用者。
        approval = {**approval, "actor": "human", "scope": proposal_id}

        target_engine = engine
        run_id = payload.get("run_id")
        if run_id is not None:
            if workspace_resolver is None:
                raise HTTPException(status_code=400, detail="run workspace resolver unavailable")
            workspace = workspace_resolver(str(run_id))
            if not workspace:
                raise HTTPException(status_code=404, detail="run_not_found")
            workspace_key = str(Path(workspace).resolve())
            target_engine = engines.setdefault(
                workspace_key,
                ApprovalApplyEngine(store=store, project_dir=workspace_key),
            )

        result = target_engine.apply(proposal_id, approval)
        if not result.success:
            raise HTTPException(status_code=400, detail=result.reason)

        return {
            "result": result.to_dict(),
            "disclaimer": "补丁已应用，审计记录已保存。delete/push/release/tag 操作未在本 milestone 范围内执行。",
        }

    @router.get("/tools/approval/audit-log")
    def get_audit_log() -> dict:
        """查看 apply 审计日志。只读。"""
        audit_log = [
            record
            for item in engines.values()
            for record in item.audit_log()
        ]
        return {
            "audit_log": audit_log,
            "total": len(audit_log),
        }

    return router
