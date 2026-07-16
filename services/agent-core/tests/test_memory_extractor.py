from __future__ import annotations

import pytest

from bolt_core.memory_provider import MemoryKind, MemoryScope


def _observation(event_type, text, **changes):
    from bolt_core.memory_extractor import MemoryEventType, MemoryObservation

    values = {
        "event_type": MemoryEventType(event_type),
        "text": text,
        "source_session": "session_123",
        "source_event": "event_123",
        "scope": MemoryScope.WORKSPACE,
        "workspace_id": "workspace_123",
        "subject_key": "subject_123",
        "repeat_count": 1,
        "is_skill_expansion": False,
        "user_instruction": None,
    }
    return MemoryObservation(**(values | changes))


def test_extractor_accepts_only_explicit_user_memory_instruction():
    from bolt_core.memory_extractor import DeterministicMemoryExtractor

    extractor = DeterministicMemoryExtractor()
    candidates = extractor.extract(_observation("user_instruction", "请记住：默认使用中文"))

    assert len(candidates) == 1
    assert candidates[0].kind is MemoryKind.USER_PREFERENCE
    assert candidates[0].content == "默认使用中文"
    assert candidates[0].evidence.value == "explicit_user"
    assert extractor.extract(_observation("user_instruction", "今天先看看这个问题")) == ()


@pytest.mark.parametrize(
    "text",
    ["请记住：   ", "remember:   ", "remember that: \n\t"],
)
def test_extractor_rejects_blank_explicit_memory_content(text):
    from bolt_core.memory_extractor import DeterministicMemoryExtractor

    assert DeterministicMemoryExtractor().extract(
        _observation("user_instruction", text)
    ) == ()


@pytest.mark.parametrize(
    "event_type",
    ["temporary_chat", "model_self_evaluation", "tool_output", "unverified_guess"],
)
def test_extractor_ignores_non_durable_observations(event_type):
    from bolt_core.memory_extractor import DeterministicMemoryExtractor

    assert DeterministicMemoryExtractor().extract(
        _observation(event_type, "我认为这是值得永久保存的信息")
    ) == ()


@pytest.mark.parametrize(
    ("event_type", "kind", "evidence", "repeat_count"),
    [
        ("confirmed_decision", MemoryKind.ARCHITECTURE_DECISION, "confirmed_decision", 1),
        ("verified_fact", MemoryKind.PROJECT_FACT, "verified_test", 1),
        ("repeated_failure", MemoryKind.FAILURE_LESSON, "repeated_failure", 2),
        ("verified_procedure", MemoryKind.PROCEDURE, "confirmed_decision", 1),
        ("task_completed", MemoryKind.TASK_OUTCOME, "completed_task", 1),
    ],
)
def test_extractor_maps_only_structured_durable_events(event_type, kind, evidence, repeat_count):
    from bolt_core.memory_extractor import DeterministicMemoryExtractor

    candidates = DeterministicMemoryExtractor().extract(
        _observation(event_type, "稳定且经过验证的结论", repeat_count=repeat_count)
    )

    assert len(candidates) == 1
    assert (candidates[0].kind, candidates[0].evidence.value) == (kind, evidence)


def test_extractor_requires_two_failures_before_emitting_lesson():
    from bolt_core.memory_extractor import DeterministicMemoryExtractor

    assert DeterministicMemoryExtractor().extract(
        _observation("repeated_failure", "不要重复无效修复", repeat_count=1)
    ) == ()


@pytest.mark.parametrize(
    "event_type",
    [
        "confirmed_decision",
        "verified_fact",
        "repeated_failure",
        "verified_procedure",
        "task_completed",
    ],
)
@pytest.mark.parametrize("text", ["", "   ", "\n\t"])
def test_extractor_rejects_blank_structured_memory(event_type, text):
    from bolt_core.memory_extractor import DeterministicMemoryExtractor

    assert DeterministicMemoryExtractor().extract(
        _observation(event_type, text, repeat_count=2)
    ) == ()


def test_extractor_does_not_hide_candidate_programming_errors(monkeypatch):
    import bolt_core.memory_extractor as module

    def broken_candidate(*_args, **_kwargs):
        raise ValueError("simulated invariant defect")

    monkeypatch.setattr(module, "MemoryCandidate", broken_candidate)

    with pytest.raises(ValueError, match="simulated invariant defect"):
        module.DeterministicMemoryExtractor().extract(
            _observation("verified_fact", "已经验证的事实")
        )


def test_skill_expansion_extracts_only_original_user_instruction():
    from bolt_core.memory_extractor import DeterministicMemoryExtractor

    observation = _observation(
        "user_instruction",
        "SKILL.md BODY password=SECRET_CANARY_123456",
        is_skill_expansion=True,
        user_instruction="请记住：提交前运行测试",
    )
    candidates = DeterministicMemoryExtractor().extract(observation)

    assert [candidate.content for candidate in candidates] == ["提交前运行测试"]
    assert "SKILL.md" not in repr(candidates)
    assert DeterministicMemoryExtractor().extract(
        _observation(
            "user_instruction",
            "SKILL.md BODY",
            is_skill_expansion=True,
            user_instruction=None,
        )
    ) == ()


@pytest.mark.parametrize(
    "text",
    ["不要记住：临时信息", "请不要记住：临时信息", "Do not remember: temporary"],
)
def test_extractor_does_not_treat_negation_as_memory_instruction(text):
    from bolt_core.memory_extractor import DeterministicMemoryExtractor

    assert DeterministicMemoryExtractor().extract(
        _observation("user_instruction", text)
    ) == ()


@pytest.mark.parametrize(
    "text",
    [
        "请记住：password=SECRET_CANARY_123456",
        "请记住：api%4Bey%3DSECRET_CANARY_123456",
        "请记住：api%254Bey%253DSECRET_CANARY_123456",
        "请记住：" + "A" * 16_385,
    ],
)
def test_extractor_fails_closed_for_rejected_candidate_content(text):
    from bolt_core.memory_extractor import DeterministicMemoryExtractor

    assert DeterministicMemoryExtractor().extract(
        _observation("user_instruction", text)
    ) == ()
