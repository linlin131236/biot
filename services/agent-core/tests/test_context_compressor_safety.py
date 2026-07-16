from __future__ import annotations

import json

import pytest

from bolt_core.context_compressor import (
    ContextBudgetExceededError,
    ContextCompressor,
    _TOKEN_ESTIMATE_RATIO,
)
from bolt_core.conversation import ConversationMessage


def _tokens(messages):
    return sum(max(1, len(message.content) // _TOKEN_ESTIMATE_RATIO) for message in messages)


@pytest.mark.parametrize(
    "marker",
    [
        "original_goal",
        "workspace_boundary",
        "current_plan",
        "unfinished_step",
        "unresolved_error",
        "permission_decision",
        "diff_summary",
        "test_summary",
    ],
)
def test_compressor_preserves_all_durable_context_markers(marker):
    protected = ConversationMessage(
        role="user", content=f"protected {marker}", metadata={marker: True}
    )
    result = ContextCompressor(recent_window=1).compress(
        [
            ConversationMessage(role="system", content="System"),
            protected,
            ConversationMessage(role="user", content="latest"),
        ],
        budget=100,
    )
    assert protected in result


def test_compressor_fails_closed_when_protected_context_exceeds_budget():
    messages = [
        ConversationMessage(role="system", content="System"),
        ConversationMessage(
            role="user", content="P" * 400, metadata={"original_goal": True}
        ),
    ]
    with pytest.raises(ContextBudgetExceededError, match="protected context"):
        ContextCompressor(recent_window=0).compress(messages, budget=50)


def test_zero_recent_window_keeps_no_unprotected_message_and_fits_budget():
    result = ContextCompressor(recent_window=0).compress(
        [
            ConversationMessage(role="system", content="S"),
            ConversationMessage(role="user", content="X" * 100),
        ],
        budget=24,
    )
    assert all(message.role == "system" for message in result)
    assert _tokens(result) <= 24


def test_nonleading_system_message_is_never_dropped():
    system = ConversationMessage(role="system", content="late safety system")
    result = ContextCompressor(recent_window=0).compress(
        [ConversationMessage(role="user", content="old"), system], budget=100
    )
    assert system in result


def test_image_artifact_reference_is_protected_from_summary_or_drop():
    image = ConversationMessage(
        role="user",
        content="[image artifact: artifact_abc123]",
        metadata={"image_artifact": {"artifact_id": "artifact_abc123"}},
    )
    result = ContextCompressor(recent_window=0).compress(
        [
            ConversationMessage(role="system", content="System"),
            ConversationMessage(role="user", content="old text"),
            image,
            ConversationMessage(role="user", content="latest"),
        ],
        budget=100,
    )
    assert image in result


def test_large_sensitive_tool_output_is_omitted_without_artifact_store():
    secret = "Bearer C4N4RY7D83CBB5XX " * 200
    result = ContextCompressor(recent_window=2).compress(
        [
            ConversationMessage(role="system", content="System"),
            ConversationMessage(role="tool", content=secret, tool_call_id="call_1"),
        ],
        budget=10_000,
    )
    tool = next(message for message in result if message.role == "tool")
    assert "C4N4RY" not in tool.content
    assert tool.metadata["tool_output_artifact_rejected"] is True


def test_compressor_offloads_large_tool_output_to_verified_artifact(tmp_path):
    from bolt_core.persistence.artifact_store import ArtifactStore

    store = ArtifactStore(tmp_path / "user-data")
    output = "tool-output-line\n" * 1000
    result = ContextCompressor(
        recent_window=2,
        artifact_store=store,
        task_id="task_123",
    ).compress(
        [
            ConversationMessage(role="system", content="System"),
            ConversationMessage(role="tool", content=output, tool_call_id="call_1"),
        ],
        budget=10_000,
    )
    tool = next(message for message in result if message.role == "tool")
    reference = tool.metadata["tool_output_artifact"]
    assert output not in tool.content
    assert reference["artifact_id"] in tool.content
    assert store.load(reference["artifact_id"]) == output


def test_sensitive_tool_output_never_creates_artifact(tmp_path):
    from bolt_core.persistence.artifact_store import ArtifactStore

    store = ArtifactStore(tmp_path / "user-data")
    secret = "Bearer C4N4RY7D83CBB5XX " * 200
    result = ContextCompressor(
        recent_window=2,
        artifact_store=store,
        task_id="task_123",
    ).compress(
        [
            ConversationMessage(role="system", content="System"),
            ConversationMessage(role="tool", content=secret, tool_call_id="call_1"),
        ],
        budget=10_000,
    )
    tool = next(message for message in result if message.role == "tool")
    assert "C4N4RY" not in tool.content
    assert tool.metadata["tool_output_artifact_rejected"] is True
    assert not (tmp_path / "user-data" / "artifacts").exists()


@pytest.mark.parametrize(
    "secret",
    [
        "password" + "x" * 140 + "=C4N4RY7D83CBB5XX",
        "ＰＡＳＳＷＯＲＤ＝C4N4RY7D83CBB5XX",
        "ＰＡＳＳＷＯＲＤ：C4N4RY7D83CBB5XX",
        "Ｂｅａｒｅｒ C4N4RY7D83CBB5XX",
        "Ｂａｓｉｃ C4N4RY7D83CBB5XX",
        "ｓｋ－abcdef123456",
        "pass\u200bword=C4N4RY7D83CBB5XX",
        "Be\u0301arer C4N4RY7D83CBB5XX",
        "Ba\u0301sic C4N4RY7D83CBB5XX",
        "passwo\u0301rd=C4N4RY7D83CBB5XX",
        "s\u0301k-abcdef123456",
    ],
)
def test_artifact_store_rejects_unicode_and_long_sensitive_assignments(tmp_path, secret):
    from bolt_core.persistence.artifact_store import ArtifactStore

    store = ArtifactStore(tmp_path / "user-data")
    with pytest.raises(ValueError):
        store.store("task_123", secret)
    assert not (tmp_path / "user-data" / "artifacts").exists()


def test_agent_loop_preserves_metadata_and_offloads_tool_content(tmp_path):
    from bolt_core.agent_loop import AgentLoop
    from bolt_core.model_gateway import (
        ModelConfig,
        ModelMessage,
        ModelRequest,
        ModelResponse,
        TokenUsage,
    )
    from bolt_core.persistence.artifact_store import ArtifactStore
    from bolt_core.tool_protocol import ToolResult
    from bolt_core.trace import TraceLog

    output = json.dumps({"output": "tool-output-line\n" * 1000})

    class Planner:
        def build_request(self, context, config):
            return ModelRequest(
                [
                    ModelMessage("system", "System"),
                    ModelMessage("user", "Goal", metadata={"original_goal": True}),
                    ModelMessage("tool", output, tool_call_id="call_1"),
                ],
                config,
            )

    class Gateway:
        def complete(self, request):
            goal = next(message for message in request.messages if message.role == "user")
            tool = next(message for message in request.messages if message.role == "tool")
            assert goal.metadata["original_goal"] is True
            assert output not in tool.content
            assert "tool output artifact" in tool.content
            return ModelResponse("completed", "done", TokenUsage(1, 1, 2), [], None)

    loop = AgentLoop(
        gateway=Gateway(),
        planner=Planner(),
        artifact_store=ArtifactStore(tmp_path / "user-data"),
    )
    result = loop.run_loop(
        "Goal",
        ModelConfig("fake", "http://localhost", None, "fake"),
        lambda: {},
        TraceLog("run_123"),
        lambda request: ToolResult(request.id, "executed", "ok"),
        lambda: [],
        max_steps=1,
    )
    assert result.status == "completed"
    artifacts = list((tmp_path / "user-data" / "artifacts").iterdir())
    assert len(artifacts) == 1


@pytest.mark.parametrize(
    "secret",
    [
        "Ｂｅａｒｅｒ C4N4RY7D83CBB5XX " * 200,
        "Be\u0301arer C4N4RY7D83CBB5XX " * 200,
    ],
)
def test_agent_loop_never_artifactizes_unicode_obfuscated_secret(tmp_path, secret):
    from bolt_core.agent_loop import AgentLoop
    from bolt_core.model_gateway import (
        ModelConfig,
        ModelMessage,
        ModelRequest,
        ModelResponse,
        TokenUsage,
    )
    from bolt_core.persistence.artifact_store import ArtifactStore
    from bolt_core.tool_protocol import ToolResult
    from bolt_core.trace import TraceLog

    class Planner:
        def build_request(self, context, config):
            return ModelRequest(
                [
                    ModelMessage("system", "System"),
                    ModelMessage("tool", secret, tool_call_id="call_1"),
                ],
                config,
            )

    class Gateway:
        def complete(self, request):
            tool = next(message for message in request.messages if message.role == "tool")
            assert "C4N4RY" not in tool.content
            return ModelResponse("completed", "done", TokenUsage(1, 1, 2), [], None)

    loop = AgentLoop(
        gateway=Gateway(),
        planner=Planner(),
        artifact_store=ArtifactStore(tmp_path / "user-data"),
    )
    result = loop.run_loop(
        "Goal",
        ModelConfig("fake", "http://localhost", None, "fake"),
        lambda: {},
        TraceLog("run_unicode"),
        lambda request: ToolResult(request.id, "executed", "ok"),
        lambda: [],
        max_steps=1,
    )
    assert result.status == "completed"
    assert not (tmp_path / "user-data" / "artifacts").exists()
