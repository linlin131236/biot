from fastapi import APIRouter, HTTPException, Query

from bolt_core.app_helpers import agent_loop_dict, agent_step_dict
from bolt_core.diff_service import DiffService
from bolt_core.persistence.errors import RuntimeSessionActionError
from bolt_core.tool_protocol import ToolRequest
from bolt_core.tool_result_api import tool_result_dict


def create_harness_router(harness) -> APIRouter:
    router = APIRouter()

    @router.post("/harness/runs")
    def create_run(payload: dict) -> dict[str, str]:
        workspace = payload.get("workspace")
        try:
            run = harness.create_run(goal=str(payload.get("goal", "")), workspace=workspace if isinstance(workspace, str) and workspace else None)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"id": run.id, "goal": run.goal, "workspace": run.workspace}

    @router.post("/harness/runs/{run_id}/tool-requests")
    def submit_tool(run_id: str, payload: dict) -> dict[str, str | None]:
        request = ToolRequest.create(payload["tool"], payload["operation"], payload.get("payload", {}))
        try:
            return tool_result_dict(harness.submit_tool_request(run_id, request))
        except RuntimeSessionActionError as exc:
            raise HTTPException(status_code=409, detail="runtime session is closed") from exc

    @router.post("/harness/runs/{run_id}/agent-steps")
    def run_agent_step(run_id: str) -> dict:
        try:
            return agent_step_dict(harness.run_agent_step(run_id))
        except RuntimeSessionActionError as exc:
            raise HTTPException(status_code=409, detail="runtime session is closed") from exc

    @router.post("/harness/runs/{run_id}/agent-loops")
    def run_agent_loop(run_id: str, payload: dict | None = None) -> dict:
        max_steps = (payload or {}).get("max_steps", 10)
        if type(max_steps) is not int or not 1 <= max_steps <= 10:
            raise HTTPException(status_code=422, detail="max_steps must be an integer between 1 and 10")
        try:
            return agent_loop_dict(harness.run_agent_loop(run_id, max_steps))
        except RuntimeSessionActionError as exc:
            raise HTTPException(status_code=409, detail="runtime session is closed") from exc

    @router.get("/harness/runs/{run_id}/trace")
    def trace(run_id: str) -> list[dict]:
        return [event.__dict__ for event in harness.trace(run_id)]

    @router.post("/harness/runs/{run_id}/close")
    def close_run(run_id: str) -> dict:
        if run_id not in harness.runs:
            raise HTTPException(status_code=404, detail="run_not_found")
        return harness.close_run(run_id)

    @router.get("/harness/runs/{run_id}/worktree")
    def worktree(run_id: str) -> dict:
        if harness.persistence is None:
            raise HTTPException(status_code=404, detail="worktree_not_found")
        try:
            row = harness.persistence.load_task_worktree(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="worktree_not_found") from exc
        payload = row["payload"]
        return {
            "task_id": row["task_id"],
            "workspace_id": row["workspace_id"],
            "revision": row["revision"],
            "source_path": payload["source_path"],
            "worktree_path": payload["worktree_path"],
            "base_commit": payload["base_commit"],
            "source_branch": payload["source_branch"],
            "branch": payload["branch_name"],
        }

    @router.get("/harness/runs/{run_id}/changes")
    def changes(run_id: str) -> dict:
        try:
            workspace = harness._workspace(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="run_not_found") from exc
        return {
            "run_id": run_id,
            "workspace": workspace,
            "changes": [
                {
                    "path": change.path,
                    "change_type": change.change_type,
                    "old_path": change.old_path,
                    "is_binary": change.is_binary,
                }
                for change in DiffService(workspace).collect_changes()
            ],
        }

    @router.get("/harness/runs/{run_id}/terminal")
    def terminal_sessions(run_id: str) -> dict:
        if run_id not in harness.runs:
            raise HTTPException(status_code=404, detail="run_not_found")
        return {"run_id": run_id, "sessions": harness.terminal_list(run_id)}

    @router.get("/harness/runs/{run_id}/terminal/{session_id}/output")
    def terminal_output(run_id: str, session_id: str,
                        offset: int = Query(default=0, ge=0),
                        limit: int = Query(default=65536, ge=0, le=65536)) -> dict:
        if run_id not in harness.runs:
            raise HTTPException(status_code=404, detail="run_not_found")
        output = harness.terminal_output(session_id, run_id, offset, limit)
        if output["status"] == "unknown":
            raise HTTPException(status_code=404, detail="terminal_session_not_found")
        return output

    @router.post("/harness/runs/{run_id}/terminal/{session_id}/poll")
    def terminal_poll(run_id: str, session_id: str) -> dict:
        if run_id not in harness.runs:
            raise HTTPException(status_code=404, detail="run_not_found")
        result = harness.terminal_poll(session_id, run_id)
        if result["status"] == "unknown":
            raise HTTPException(status_code=404, detail="terminal_session_not_found")
        return result

    @router.post("/harness/runs/{run_id}/terminal/{session_id}/kill")
    def terminal_kill(run_id: str, session_id: str) -> dict:
        if run_id not in harness.runs:
            raise HTTPException(status_code=404, detail="run_not_found")
        try:
            result = harness.terminal_kill(session_id, run_id)
        except RuntimeSessionActionError as exc:
            raise HTTPException(status_code=409, detail="runtime session is closed") from exc
        if result["status"] == "unknown":
            raise HTTPException(status_code=404, detail="terminal_session_not_found")
        return result

    @router.post("/harness/runs/{run_id}/terminal/{session_id}/stdin")
    def terminal_stdin(run_id: str, session_id: str, payload: dict) -> dict:
        if run_id not in harness.runs:
            raise HTTPException(status_code=404, detail="run_not_found")
        try:
            result = harness.terminal_stdin(session_id, str(payload.get("text", "")), run_id)
        except RuntimeSessionActionError as exc:
            raise HTTPException(status_code=409, detail="runtime session is closed") from exc
        if result["status"] == "unknown":
            raise HTTPException(status_code=404, detail="terminal_session_not_found")
        return result

    @router.post("/harness/runs/{run_id}/terminal/{session_id}/resize")
    def terminal_resize(run_id: str, session_id: str, payload: dict) -> dict:
        if run_id not in harness.runs:
            raise HTTPException(status_code=404, detail="run_not_found")
        try:
            result = harness.terminal_resize(session_id, int(payload.get("cols", 80)), int(payload.get("rows", 24)), run_id)
        except RuntimeSessionActionError as exc:
            raise HTTPException(status_code=409, detail="runtime session is closed") from exc
        if result["status"] == "unknown":
            raise HTTPException(status_code=404, detail="terminal_session_not_found")
        return result

    return router
