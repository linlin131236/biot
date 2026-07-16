"""Deterministic admission boundary for proposed long-term memories."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
import unicodedata
from typing import Sequence

from bolt_core.memory_policy import validate_memory_content
from bolt_core.memory_provider import MemoryKind, MemoryRecord, MemoryScope
from bolt_core.persistence.models import validate_identifier


class MemoryEvidence(str, Enum):
    EXPLICIT_USER = "explicit_user"
    CONFIRMED_DECISION = "confirmed_decision"
    VERIFIED_TEST = "verified_test"
    REPEATED_FAILURE = "repeated_failure"
    COMPLETED_TASK = "completed_task"
    MODEL_GUESS = "model_guess"


class MemoryAdmissionStatus(str, Enum):
    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"
    NEEDS_CONFIRMATION = "needs_confirmation"
    REJECTED = "rejected"


@dataclass(frozen=True)
class MemoryCandidate:
    kind: MemoryKind
    scope: MemoryScope
    workspace_id: str | None
    source_session: str
    source_event: str
    subject_key: str
    content: str = field(repr=False)
    importance: float = 0.5
    confidence: float = 0.5
    evidence: MemoryEvidence = MemoryEvidence.MODEL_GUESS
    repeat_count: int = 1

    def __post_init__(self) -> None:
        validate_memory_content(self.content)
        if not isinstance(self.kind, MemoryKind) or not isinstance(self.scope, MemoryScope):
            raise ValueError("invalid memory candidate")
        if (self.scope is MemoryScope.WORKSPACE) != (self.workspace_id is not None):
            raise ValueError("invalid memory candidate")
        if self.workspace_id is not None:
            validate_identifier(self.workspace_id)
        validate_identifier(self.source_session)
        validate_identifier(self.source_event)
        validate_identifier(self.subject_key)
        if not isinstance(self.evidence, MemoryEvidence):
            raise ValueError("invalid memory candidate")
        if not _unit_interval(self.importance) or not _unit_interval(self.confidence):
            raise ValueError("invalid memory candidate")
        if type(self.repeat_count) is not int or self.repeat_count < 1:
            raise ValueError("invalid memory candidate")


@dataclass(frozen=True)
class MemoryAdmission:
    status: MemoryAdmissionStatus
    related_memory_ids: tuple[str, ...] = ()


class MemoryCandidatePolicy:
    def evaluate(
        self,
        candidate: MemoryCandidate,
        existing: Sequence[tuple[MemoryRecord, str]],
    ) -> MemoryAdmission:
        if not _evidence_is_durable(candidate):
            return MemoryAdmission(MemoryAdmissionStatus.REJECTED)
        related = [
            record
            for record, subject_key in existing
            if subject_key == candidate.subject_key
            and record.kind is candidate.kind
            and record.scope is candidate.scope
            and record.workspace_id == candidate.workspace_id
            and record.status.value == "active"
        ]
        related_ids = tuple(sorted({record.memory_id for record in related}))
        if related and all(
            _normalized(record.content) == _normalized(candidate.content)
            for record in related
        ):
            return MemoryAdmission(MemoryAdmissionStatus.DUPLICATE, related_ids)
        if related:
            return MemoryAdmission(
                MemoryAdmissionStatus.NEEDS_CONFIRMATION,
                related_ids,
            )
        return MemoryAdmission(MemoryAdmissionStatus.ACCEPTED)


def _evidence_is_durable(candidate: MemoryCandidate) -> bool:
    allowed = {
        MemoryKind.USER_PREFERENCE: {MemoryEvidence.EXPLICIT_USER},
        MemoryKind.ARCHITECTURE_DECISION: {MemoryEvidence.CONFIRMED_DECISION},
        MemoryKind.PROJECT_FACT: {MemoryEvidence.VERIFIED_TEST},
        MemoryKind.FAILURE_LESSON: {MemoryEvidence.REPEATED_FAILURE},
        MemoryKind.PROCEDURE: {
            MemoryEvidence.CONFIRMED_DECISION,
            MemoryEvidence.REPEATED_FAILURE,
        },
        MemoryKind.TASK_OUTCOME: {MemoryEvidence.COMPLETED_TASK},
    }
    if candidate.evidence not in allowed[candidate.kind]:
        return False
    return not (
        candidate.evidence is MemoryEvidence.REPEATED_FAILURE
        and candidate.repeat_count < 2
    )


def _normalized(content: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", content).casefold().split())


def _unit_interval(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and 0 <= value <= 1
    )
