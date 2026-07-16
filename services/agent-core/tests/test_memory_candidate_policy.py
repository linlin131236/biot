from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from bolt_core.memory_provider import (
    MemoryKind,
    MemoryRecord,
    MemoryScope,
    MemoryStatus,
)


def _existing(content="项目数据库是 SQLite", *, subject_key="project_database"):
    now = datetime.now(UTC).isoformat()
    record = MemoryRecord(
        "memory_existing",
        MemoryKind.PROJECT_FACT,
        MemoryScope.WORKSPACE,
        "workspace_123",
        "session_old",
        "event_old",
        content,
        now,
        now,
        0.8,
        0.9,
        None,
        MemoryStatus.ACTIVE,
        0,
    )
    return record, subject_key


def test_memory_candidate_rejects_secret_and_redacts_repr():
    from bolt_core.memory_candidate import MemoryCandidate, MemoryEvidence

    safe = MemoryCandidate(
        MemoryKind.PROJECT_FACT,
        MemoryScope.WORKSPACE,
        "workspace_123",
        "session_123",
        "event_123",
        "project_database",
        "项目数据库是 SQLite",
        0.8,
        0.9,
        MemoryEvidence.VERIFIED_TEST,
        1,
    )
    assert "项目数据库是 SQLite" not in repr(safe)

    with pytest.raises(ValueError):
        MemoryCandidate(
            MemoryKind.PROJECT_FACT,
            MemoryScope.WORKSPACE,
            "workspace_123",
            "session_123",
            "event_123",
            "project_database",
            "password=SECRET_CANARY_123456",
            0.8,
            0.9,
            MemoryEvidence.VERIFIED_TEST,
            1,
        )


@pytest.mark.parametrize(
    ("kind", "evidence", "repeat_count", "expected"),
    [
        ("user_preference", "explicit_user", 1, "accepted"),
        ("architecture_decision", "confirmed_decision", 1, "accepted"),
        ("project_fact", "verified_test", 1, "accepted"),
        ("failure_lesson", "repeated_failure", 2, "accepted"),
        ("failure_lesson", "repeated_failure", 1, "rejected"),
        ("procedure", "repeated_failure", 1, "rejected"),
        ("procedure", "repeated_failure", 2, "accepted"),
        ("task_outcome", "completed_task", 1, "accepted"),
        ("project_fact", "model_guess", 1, "rejected"),
    ],
)
def test_candidate_policy_requires_durable_evidence(kind, evidence, repeat_count, expected):
    from bolt_core.memory_candidate import (
        MemoryCandidate,
        MemoryCandidatePolicy,
        MemoryEvidence,
    )

    candidate = MemoryCandidate(
        MemoryKind(kind),
        MemoryScope.WORKSPACE,
        "workspace_123",
        "session_123",
        "event_123",
        "subject_123",
        "可复用且经过确认的信息",
        0.8,
        0.9,
        MemoryEvidence(evidence),
        repeat_count,
    )

    assert MemoryCandidatePolicy().evaluate(candidate, []).status.value == expected


def test_candidate_policy_deduplicates_and_requires_confirmation_for_conflict():
    from bolt_core.memory_candidate import (
        MemoryCandidate,
        MemoryCandidatePolicy,
        MemoryEvidence,
    )

    policy = MemoryCandidatePolicy()
    existing, subject_key = _existing()
    duplicate = MemoryCandidate(
        MemoryKind.PROJECT_FACT,
        MemoryScope.WORKSPACE,
        "workspace_123",
        "session_123",
        "event_123",
        subject_key,
        "项目数据库是 SQLite",
        0.8,
        0.9,
        MemoryEvidence.VERIFIED_TEST,
        1,
    )
    conflict = MemoryCandidate(
        MemoryKind.PROJECT_FACT,
        MemoryScope.WORKSPACE,
        "workspace_123",
        "session_123",
        "event_124",
        subject_key,
        "项目数据库是 PostgreSQL",
        0.8,
        0.9,
        MemoryEvidence.VERIFIED_TEST,
        1,
    )

    duplicate_result = policy.evaluate(duplicate, [(existing, subject_key)])
    conflict_result = policy.evaluate(conflict, [(existing, subject_key)])

    assert duplicate_result.status.value == "duplicate"
    assert duplicate_result.related_memory_ids == ("memory_existing",)
    assert conflict_result.status.value == "needs_confirmation"
    assert conflict_result.related_memory_ids == ("memory_existing",)


def test_candidate_policy_reports_mixed_duplicate_and_conflict_once_each():
    from bolt_core.memory_candidate import (
        MemoryCandidate,
        MemoryCandidatePolicy,
        MemoryEvidence,
    )

    existing, subject_key = _existing()
    conflicting = replace(
        existing,
        memory_id="memory_conflict",
        content="项目数据库是 PostgreSQL",
    )
    candidate = MemoryCandidate(
        MemoryKind.PROJECT_FACT,
        MemoryScope.WORKSPACE,
        "workspace_123",
        "session_123",
        "event_123",
        subject_key,
        "项目数据库是  ＳＱＬｉｔｅ ",
        0.8,
        0.9,
        MemoryEvidence.VERIFIED_TEST,
        1,
    )

    result = MemoryCandidatePolicy().evaluate(
        candidate,
        [(existing, subject_key), (conflicting, subject_key), (existing, subject_key)],
    )

    assert result.status.value == "needs_confirmation"
    assert result.related_memory_ids == ("memory_conflict", "memory_existing")


def test_candidate_policy_enforces_full_kind_evidence_matrix():
    from bolt_core.memory_candidate import (
        MemoryCandidate,
        MemoryCandidatePolicy,
        MemoryEvidence,
    )

    allowed = {
        (MemoryKind.USER_PREFERENCE, MemoryEvidence.EXPLICIT_USER),
        (MemoryKind.ARCHITECTURE_DECISION, MemoryEvidence.CONFIRMED_DECISION),
        (MemoryKind.PROJECT_FACT, MemoryEvidence.VERIFIED_TEST),
        (MemoryKind.FAILURE_LESSON, MemoryEvidence.REPEATED_FAILURE),
        (MemoryKind.PROCEDURE, MemoryEvidence.CONFIRMED_DECISION),
        (MemoryKind.PROCEDURE, MemoryEvidence.REPEATED_FAILURE),
        (MemoryKind.TASK_OUTCOME, MemoryEvidence.COMPLETED_TASK),
    }
    policy = MemoryCandidatePolicy()
    for kind in MemoryKind:
        for evidence in MemoryEvidence:
            candidate = MemoryCandidate(
                kind,
                MemoryScope.WORKSPACE,
                "workspace_123",
                "session_123",
                "event_123",
                "subject_123",
                "稳定且可复用的事实",
                0.8,
                0.9,
                evidence,
                2,
            )
            expected = "accepted" if (kind, evidence) in allowed else "rejected"
            assert policy.evaluate(candidate, []).status.value == expected


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("subject_key", ""),
        ("subject_key", "x" * 129),
        ("importance", float("nan")),
        ("confidence", float("inf")),
        ("importance", True),
        ("repeat_count", True),
        ("repeat_count", 0),
    ],
)
def test_memory_candidate_rejects_structural_boundary_values(field, value):
    from bolt_core.memory_candidate import MemoryCandidate, MemoryEvidence

    values = {
        "kind": MemoryKind.PROJECT_FACT,
        "scope": MemoryScope.WORKSPACE,
        "workspace_id": "workspace_123",
        "source_session": "session_123",
        "source_event": "event_123",
        "subject_key": "subject_123",
        "content": "稳定且可复用的事实",
        "importance": 0.8,
        "confidence": 0.9,
        "evidence": MemoryEvidence.VERIFIED_TEST,
        "repeat_count": 1,
    }

    with pytest.raises(ValueError):
        MemoryCandidate(**(values | {field: value}))
