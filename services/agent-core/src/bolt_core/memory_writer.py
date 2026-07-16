"""Policy-gated, atomic persistence for durable memory candidates."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Callable, Sequence
from uuid import uuid4

from bolt_core.memory_candidate import (
    MemoryAdmissionStatus,
    MemoryCandidate,
    MemoryCandidatePolicy,
)
from bolt_core.memory_provider import MemoryRecord, MemoryStatus
from bolt_core.persistence.errors import (
    MemorySubjectConflictError,
    PersistenceConflictError,
)


@dataclass(frozen=True)
class MemoryWriteResult:
    status: MemoryAdmissionStatus
    memory_id: str | None = None
    related_memory_ids: tuple[str, ...] = ()


class MemoryWriter:
    def __init__(
        self,
        repository,
        *,
        memory_id_factory: Callable[[], str] | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository = repository
        self._memory_id_factory = memory_id_factory or (
            lambda: f"memory_{uuid4().hex}"
        )
        self._clock = clock or (lambda: datetime.now(UTC))
        self._policy = MemoryCandidatePolicy()

    def write(
        self,
        candidate: MemoryCandidate,
        *,
        confirmed_related_ids: Sequence[str] = (),
    ) -> MemoryWriteResult:
        if not isinstance(candidate, MemoryCandidate):
            raise ValueError("invalid memory candidate")
        confirmed = tuple(sorted(set(confirmed_related_ids)))
        for _attempt in range(3):
            existing = self._repository.list_memory_subject(
                candidate.kind,
                candidate.scope,
                candidate.workspace_id,
                candidate.subject_key,
            )
            admission = self._policy.evaluate(
                candidate,
                [(record, record.subject_key) for record in existing],
            )
            if admission.status is MemoryAdmissionStatus.REJECTED:
                return MemoryWriteResult(admission.status)
            if admission.status is MemoryAdmissionStatus.DUPLICATE:
                return MemoryWriteResult(
                    admission.status,
                    related_memory_ids=admission.related_memory_ids,
                )
            if admission.status is MemoryAdmissionStatus.NEEDS_CONFIRMATION:
                if confirmed != admission.related_memory_ids:
                    return MemoryWriteResult(
                        admission.status,
                        related_memory_ids=admission.related_memory_ids,
                    )
            elif confirmed:
                return MemoryWriteResult(MemoryAdmissionStatus.REJECTED)

            now = self._clock().astimezone(UTC).isoformat()
            record = MemoryRecord(
                self._memory_id_factory(),
                candidate.kind,
                candidate.scope,
                candidate.workspace_id,
                candidate.source_session,
                candidate.source_event,
                candidate.content,
                now,
                now,
                candidate.importance,
                candidate.confidence,
                None,
                MemoryStatus.ACTIVE,
                0,
                candidate.subject_key,
            )
            expected = tuple((item.memory_id, item.revision) for item in existing)
            try:
                self._repository.replace_memory_subject(record, expected)
            except MemorySubjectConflictError:
                if confirmed:
                    refreshed = self._repository.list_memory_subject(
                        candidate.kind,
                        candidate.scope,
                        candidate.workspace_id,
                        candidate.subject_key,
                    )
                    return MemoryWriteResult(
                        MemoryAdmissionStatus.NEEDS_CONFIRMATION,
                        related_memory_ids=tuple(
                            item.memory_id for item in refreshed
                        ),
                    )
                continue
            return MemoryWriteResult(
                MemoryAdmissionStatus.ACCEPTED,
                record.memory_id,
                tuple(item.memory_id for item in existing),
            )
        raise PersistenceConflictError("memory admission conflict")
