from __future__ import annotations

from datetime import UTC, datetime

import pytest

from bolt_core.memory_candidate import (
    MemoryCandidate,
    MemoryCandidatePolicy,
    MemoryEvidence,
)
from bolt_core.memory_provider import (
    MemoryKind,
    MemoryRecord,
    MemoryScope,
    MemoryStatus,
)


def _candidate(**changes):
    values = {
        "kind": MemoryKind.PROJECT_FACT,
        "scope": MemoryScope.WORKSPACE,
        "workspace_id": "workspace_a",
        "source_session": "session_123",
        "source_event": "event_123",
        "subject_key": "project_database",
        "content": "项目数据库是 SQLite",
        "importance": 0.8,
        "confidence": 0.9,
        "evidence": MemoryEvidence.VERIFIED_TEST,
        "repeat_count": 1,
    }
    return MemoryCandidate(**(values | changes))


def _record(**changes):
    now = datetime.now(UTC).isoformat()
    values = {
        "memory_id": "memory_existing",
        "kind": MemoryKind.PROJECT_FACT,
        "scope": MemoryScope.WORKSPACE,
        "workspace_id": "workspace_a",
        "source_session": "session_old",
        "source_event": "event_old",
        "content": "项目数据库是 PostgreSQL",
        "created_at": now,
        "updated_at": now,
        "importance": 0.8,
        "confidence": 0.9,
        "last_used_at": None,
        "status": MemoryStatus.ACTIVE,
        "revision": 0,
    }
    return MemoryRecord(**(values | changes))


@pytest.mark.parametrize(
    ("candidate_changes", "record_changes"),
    [
        ({"workspace_id": "workspace_a"}, {"workspace_id": "workspace_b"}),
        (
            {"scope": MemoryScope.USER_GLOBAL, "workspace_id": None},
            {"scope": MemoryScope.WORKSPACE, "workspace_id": "workspace_a"},
        ),
        (
            {"scope": MemoryScope.WORKSPACE, "workspace_id": "workspace_a"},
            {"scope": MemoryScope.USER_GLOBAL, "workspace_id": None},
        ),
    ],
)
def test_candidate_policy_does_not_cross_scope_or_workspace(candidate_changes, record_changes):
    result = MemoryCandidatePolicy().evaluate(
        _candidate(**candidate_changes), [(_record(**record_changes), "project_database")]
    )

    assert result.status.value == "accepted"


@pytest.mark.parametrize(
    "status", [MemoryStatus.DISABLED, MemoryStatus.DELETED, MemoryStatus.SUPERSEDED]
)
def test_candidate_policy_ignores_non_active_existing_records(status):
    result = MemoryCandidatePolicy().evaluate(
        _candidate(), [(_record(status=status), "project_database")]
    )

    assert result.status.value == "accepted"


@pytest.mark.parametrize("subject_key", ["x", "x" * 128])
def test_candidate_accepts_identifier_boundaries(subject_key):
    assert _candidate(subject_key=subject_key).subject_key == subject_key


@pytest.mark.parametrize("subject_key", ["", "x" * 129, "bad key", "bad/key"])
def test_candidate_rejects_invalid_subject_identifiers(subject_key):
    with pytest.raises(ValueError):
        _candidate(subject_key=subject_key)


@pytest.mark.parametrize("field", ["importance", "confidence"])
@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf"), True])
def test_candidate_rejects_non_finite_and_boolean_scores(field, value):
    with pytest.raises(ValueError):
        _candidate(**{field: value})
