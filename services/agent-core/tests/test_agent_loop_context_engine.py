from bolt_core.agent_loop import AgentLoop
from bolt_core.model_gateway import (
    ModelConfig, ModelMessage, ModelRequest, ModelResponse, TokenUsage,
)
from bolt_core.persistence.database import Database
from bolt_core.persistence.repositories import ControlPlaneRepository
from bolt_core.tool_protocol import ToolResult
from bolt_core.trace import TraceLog


def test_agent_loop_persists_model_aware_compaction_before_gateway_call(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/AgentContext")
    repository.create_runtime_task(
        "task_run_123", workspace_id, "run_123", "bolt-native", "external_123", {}
    )
    callbacks = []

    class MemoryProvider:
        def before_compaction(self, messages, *, session_id):
            callbacks.append((session_id, len(messages)))

    class Planner:
        def build_request(self, context, config):
            return ModelRequest(
                [ModelMessage("user", f"chunk-{index}-" + "x" * 200) for index in range(20)],
                config,
            )

    class Gateway:
        def complete(self, request):
            assert len(request.messages) < 20
            assert repository.load_active_context_snapshot("run_123")["revision"] == 0
            return ModelResponse("completed", "done", TokenUsage(1, 1, 2), [], None)

    loop = AgentLoop(
        gateway=Gateway(),
        planner=Planner(),
        context_repository=repository,
        memory_provider=MemoryProvider(),
    )
    result = loop.run_loop(
        "goal",
        ModelConfig(
            "fake", "http://localhost", None, "fake-model",
            context_window=1_000,
            max_output_tokens=100,
            context_safety_reserve=100,
        ),
        lambda: {},
        TraceLog("run_123"),
        lambda request: ToolResult(request.id, "executed", "ok"),
        lambda: [],
        max_steps=1,
    )

    assert result.status == "completed"
    assert callbacks[0] == ("run_123", 20)
    assert all(session_id == "run_123" for session_id, _ in callbacks)


def test_agent_step_persists_compaction_before_gateway_call(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/AgentStepContext")
    repository.create_runtime_task(
        "task_run_step", workspace_id, "run_step", "bolt-native", "external_step", {}
    )

    class MemoryProvider:
        def before_compaction(self, messages, *, session_id):
            assert session_id == "run_step"

    class Planner:
        def build_request(self, context, config):
            return ModelRequest(
                [ModelMessage("user", "x" * 200) for _ in range(20)], config
            )

    class Gateway:
        def complete(self, request):
            assert len(request.messages) < 20
            assert repository.load_active_context_snapshot("run_step")["revision"] == 0
            return ModelResponse("completed", "done", TokenUsage(1, 1, 2), [], None)

    loop = AgentLoop(
        gateway=Gateway(), planner=Planner(), context_repository=repository,
        memory_provider=MemoryProvider(),
    )
    result = loop.run_step(
        "goal",
        ModelConfig(
            "fake", "http://localhost", None, "fake", context_window=1_000,
            max_output_tokens=100, context_safety_reserve=100,
        ),
        {},
        TraceLog("run_step"),
        lambda request: ToolResult(request.id, "executed", "ok"),
    )

    assert result.status == "completed"


def test_agent_loop_bounds_compactor_owner_for_maximum_runtime_id(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/LongRuntime")
    runtime_id = "r" * 128
    repository.create_runtime_task(
        "task_boundary", workspace_id, runtime_id, "bolt-native", "external_boundary", {}
    )

    class MemoryProvider:
        def before_compaction(self, messages, *, session_id):
            assert session_id == runtime_id

    class Planner:
        def build_request(self, context, config):
            return ModelRequest(
                [ModelMessage("user", "x" * 200) for _ in range(20)], config
            )

    class Gateway:
        def complete(self, request):
            return ModelResponse("completed", "done", TokenUsage(1, 1, 2), [], None)

    result = AgentLoop(
        gateway=Gateway(), planner=Planner(), context_repository=repository,
        memory_provider=MemoryProvider(),
    ).run_loop(
        "goal",
        ModelConfig(
            "fake", "http://localhost", None, "fake", context_window=1_000,
            max_output_tokens=100, context_safety_reserve=100,
        ),
        lambda: {},
        TraceLog(runtime_id),
        lambda request: ToolResult(request.id, "executed", "ok"),
        lambda: [],
        max_steps=1,
    )

    assert result.status == "completed"
    assert repository.load_active_context_snapshot(runtime_id)["revision"] >= 0
