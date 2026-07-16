from __future__ import annotations

from dataclasses import fields
from datetime import UTC, datetime
from importlib import import_module

import pytest


def test_memory_provider_contract_declares_required_records_and_lifecycle():
    module = import_module("bolt_core.memory_provider")

    assert {kind.value for kind in module.MemoryKind} == {
        "user_preference",
        "project_fact",
        "architecture_decision",
        "failure_lesson",
        "procedure",
        "task_outcome",
    }
    assert [field.name for field in fields(module.MemoryRecord)] == [
        "memory_id",
        "kind",
        "scope",
        "workspace_id",
        "source_session",
        "source_event",
        "content",
        "created_at",
        "updated_at",
        "importance",
        "confidence",
        "last_used_at",
            "status",
            "revision",
            "subject_key",
        ]
    assert module.MemoryProvider.__abstractmethods__ == {
        "initialize",
        "prefetch",
        "sync_turn",
        "before_compaction",
        "on_session_end",
        "on_delegation",
        "on_session_switch",
        "shutdown",
    }


def test_memory_record_enforces_scope_bounds_and_redacts_repr():
    module = import_module("bolt_core.memory_provider")
    now = datetime.now(UTC).isoformat()
    values = {
        "memory_id": "memory_123",
        "kind": module.MemoryKind.PROJECT_FACT,
        "scope": module.MemoryScope.WORKSPACE,
        "workspace_id": "workspace_123",
        "source_session": "session_123",
        "source_event": "event_123",
        "content": "项目使用 SQLite FTS5",
        "created_at": now,
        "updated_at": now,
        "importance": 0.8,
        "confidence": 0.9,
        "last_used_at": None,
        "status": module.MemoryStatus.ACTIVE,
        "revision": 0,
    }

    record = module.MemoryRecord(**values)

    assert "项目使用 SQLite FTS5" not in repr(record)
    with pytest.raises(ValueError):
        module.MemoryRecord(**(values | {"workspace_id": None}))
    with pytest.raises(ValueError):
        module.MemoryRecord(
            **(values | {
                "scope": module.MemoryScope.USER_GLOBAL,
                "workspace_id": "workspace_123",
            })
        )
    with pytest.raises(ValueError):
        module.MemoryRecord(**(values | {"importance": 1.1}))
    with pytest.raises(ValueError):
        module.MemoryRecord(**(values | {"revision": True}))
    with pytest.raises(ValueError):
        module.MemoryRecord(**(values | {"workspace_id": ""}))
    with pytest.raises(ValueError):
        module.MemoryRecord(**(values | {"kind": "project_fact"}))
    with pytest.raises(ValueError):
        module.MemoryRecord(**(values | {"created_at": "not-a-timestamp"}))
    with pytest.raises(ValueError):
        module.MemoryRecord(**(values | {"last_used_at": "SECRET_CANARY"}))


def test_memory_recall_exposes_reason_and_score_components():
    module = import_module("bolt_core.memory_provider")

    assert [field.name for field in fields(module.MemoryRecall)] == [
        "record",
        "score",
        "reasons",
        "score_components",
    ]


def test_memory_recall_rejects_non_finite_score_and_freezes_collections():
    module = import_module("bolt_core.memory_provider")
    now = datetime.now(UTC).isoformat()
    record = module.MemoryRecord(
        "memory_123",
        module.MemoryKind.PROJECT_FACT,
        module.MemoryScope.WORKSPACE,
        "workspace_123",
        "session_123",
        "event_123",
        "项目使用 SQLite FTS5",
        now,
        now,
        0.8,
        0.9,
        None,
        module.MemoryStatus.ACTIVE,
        0,
    )
    reasons = ["workspace_match"]
    components = {"importance": 0.8}
    recall = module.MemoryRecall(record, 0.8, reasons, components)
    reasons.append("mutated")
    components["importance"] = 0.1

    assert recall.reasons == ("workspace_match",)
    assert recall.score_components["importance"] == 0.8
    with pytest.raises(TypeError):
        recall.score_components["importance"] = 0.1
    with pytest.raises(ValueError):
        module.MemoryRecall(record, float("nan"), (), {})
    with pytest.raises(ValueError):
        module.MemoryRecall(record, 0.8, [["nested"]], {})
    with pytest.raises(ValueError):
        module.MemoryRecall(record, 0.8, (), {object(): 0.8})
