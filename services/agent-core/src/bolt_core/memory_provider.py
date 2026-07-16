"""Bolt-owned long-term memory provider contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
import math
from types import MappingProxyType
from typing import Mapping, Sequence

from bolt_core.memory_policy import validate_memory_content


class MemoryKind(str, Enum):
    USER_PREFERENCE = "user_preference"
    PROJECT_FACT = "project_fact"
    ARCHITECTURE_DECISION = "architecture_decision"
    FAILURE_LESSON = "failure_lesson"
    PROCEDURE = "procedure"
    TASK_OUTCOME = "task_outcome"


class MemoryScope(str, Enum):
    USER_GLOBAL = "user_global"
    WORKSPACE = "workspace"


class MemoryStatus(str, Enum):
    ACTIVE = "active"
    DISABLED = "disabled"
    DELETED = "deleted"
    SUPERSEDED = "superseded"


@dataclass(frozen=True)
class MemoryRecord:
    memory_id: str
    kind: MemoryKind
    scope: MemoryScope
    workspace_id: str | None
    source_session: str
    source_event: str
    content: str = field(repr=False)
    created_at: str
    updated_at: str
    importance: float
    confidence: float
    last_used_at: str | None
    status: MemoryStatus
    revision: int
    subject_key: str = ""

    def __post_init__(self) -> None:
        validate_memory_content(self.content)
        if not self.subject_key:
            object.__setattr__(self, "subject_key", self.memory_id)
        if (
            not isinstance(self.kind, MemoryKind)
            or not isinstance(self.scope, MemoryScope)
            or not isinstance(self.status, MemoryStatus)
        ):
            raise ValueError("invalid memory record")
        if (self.scope is MemoryScope.WORKSPACE) != (self.workspace_id is not None):
            raise ValueError("invalid memory record")
        if self.workspace_id is not None and not self.workspace_id.strip():
            raise ValueError("invalid memory record")
        created_at = _timestamp(self.created_at)
        updated_at = _timestamp(self.updated_at)
        if created_at > updated_at:
            raise ValueError("invalid memory record")
        if self.last_used_at is not None:
            object.__setattr__(self, "last_used_at", _timestamp(self.last_used_at).isoformat())
        object.__setattr__(self, "created_at", created_at.isoformat())
        object.__setattr__(self, "updated_at", updated_at.isoformat())
        if not _unit_interval(self.importance) or not _unit_interval(self.confidence):
            raise ValueError("invalid memory record")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int):
            raise ValueError("invalid memory record")
        if self.revision < 0:
            raise ValueError("invalid memory record")


@dataclass(frozen=True)
class MemoryRecall:
    record: MemoryRecord
    score: float
    reasons: tuple[str, ...]
    score_components: Mapping[str, float]

    def __post_init__(self) -> None:
        if not _finite_nonnegative(self.score):
            raise ValueError("invalid memory recall")
        components = dict(self.score_components)
        if (
            any(not isinstance(reason, str) for reason in self.reasons)
            or any(not isinstance(key, str) for key in components)
            or any(not _finite_nonnegative(value) for value in components.values())
        ):
            raise ValueError("invalid memory recall")
        object.__setattr__(self, "reasons", tuple(self.reasons))
        object.__setattr__(self, "score_components", MappingProxyType(components))


def _unit_interval(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and 0 <= value <= 1
    )


def _finite_nonnegative(value: object) -> bool:
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
        and value >= 0
    )


def _timestamp(value: object) -> datetime:
    if not isinstance(value, str):
        raise ValueError("invalid memory record")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError("invalid memory record") from error
    if parsed.tzinfo is None:
        raise ValueError("invalid memory record")
    return parsed.astimezone(UTC)


class MemoryProvider(ABC):
    @abstractmethod
    def initialize(self, session_id: str, *, workspace_id: str | None) -> None:
        """Prepare the provider for one Bolt session."""

    @abstractmethod
    def prefetch(
        self,
        query: str,
        *,
        session_id: str,
        workspace_id: str | None,
        limit: int,
        token_budget: int,
    ) -> Sequence[MemoryRecall]:
        """Return bounded memories relevant to the next turn."""

    @abstractmethod
    def sync_turn(
        self,
        user_message: str,
        assistant_message: str,
        *,
        session_id: str,
        tool_events: Sequence[Mapping[str, object]] = (),
    ) -> None:
        """Observe a completed turn without delaying the next turn."""

    @abstractmethod
    def before_compaction(
        self, messages: Sequence[Mapping[str, object]], *, session_id: str
    ) -> None:
        """Observe stable facts before Bolt compacts context."""

    @abstractmethod
    def on_session_end(
        self, messages: Sequence[Mapping[str, object]], *, session_id: str
    ) -> None:
        """Observe the final session transcript boundary."""

    @abstractmethod
    def on_delegation(
        self,
        task: str,
        result: str,
        *,
        session_id: str,
        child_session_id: str,
    ) -> None:
        """Observe a completed delegation from the parent session."""

    @abstractmethod
    def on_session_switch(
        self,
        previous_session_id: str,
        session_id: str,
        *,
        workspace_id: str | None,
    ) -> None:
        """Replace session-local provider state without cross-session leakage."""

    @abstractmethod
    def shutdown(self) -> None:
        """Release provider resources with bounded cleanup."""
