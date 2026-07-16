"""Deterministic extraction of durable memory candidates from trusted events."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import re

from bolt_core.memory_candidate import MemoryCandidate, MemoryEvidence
from bolt_core.memory_policy import MemoryPolicyError
from bolt_core.memory_provider import MemoryKind, MemoryScope
from bolt_core.persistence.models import validate_identifier


class MemoryEventType(str, Enum):
    USER_INSTRUCTION = "user_instruction"
    CONFIRMED_DECISION = "confirmed_decision"
    VERIFIED_FACT = "verified_fact"
    REPEATED_FAILURE = "repeated_failure"
    VERIFIED_PROCEDURE = "verified_procedure"
    TASK_COMPLETED = "task_completed"
    TEMPORARY_CHAT = "temporary_chat"
    MODEL_SELF_EVALUATION = "model_self_evaluation"
    TOOL_OUTPUT = "tool_output"
    UNVERIFIED_GUESS = "unverified_guess"


@dataclass(frozen=True)
class MemoryObservation:
    event_type: MemoryEventType
    text: str = field(repr=False)
    source_session: str = ""
    source_event: str = ""
    scope: MemoryScope = MemoryScope.WORKSPACE
    workspace_id: str | None = None
    subject_key: str = ""
    repeat_count: int = 1
    is_skill_expansion: bool = False
    user_instruction: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.event_type, MemoryEventType):
            raise ValueError("invalid memory observation")
        if not isinstance(self.text, str) or not isinstance(self.scope, MemoryScope):
            raise ValueError("invalid memory observation")
        if (self.scope is MemoryScope.WORKSPACE) != (self.workspace_id is not None):
            raise ValueError("invalid memory observation")
        validate_identifier(self.source_session)
        validate_identifier(self.source_event)
        validate_identifier(self.subject_key)
        if self.workspace_id is not None:
            validate_identifier(self.workspace_id)
        if type(self.repeat_count) is not int or self.repeat_count < 1:
            raise ValueError("invalid memory observation")
        if type(self.is_skill_expansion) is not bool:
            raise ValueError("invalid memory observation")
        if self.user_instruction is not None and not isinstance(self.user_instruction, str):
            raise ValueError("invalid memory observation")


class DeterministicMemoryExtractor:
    def extract(self, observation: MemoryObservation) -> tuple[MemoryCandidate, ...]:
        if observation.event_type in _IGNORED_EVENTS:
            return ()
        text = _source_text(observation)
        if text is None or not text.strip():
            return ()
        mapping = _EVENT_MAPPING.get(observation.event_type)
        if mapping is None:
            return ()
        kind, evidence = mapping
        if observation.event_type is MemoryEventType.USER_INSTRUCTION:
            text = _explicit_memory_content(text)
            if text is None or not text.strip():
                return ()
        if evidence is MemoryEvidence.REPEATED_FAILURE and observation.repeat_count < 2:
            return ()
        try:
            candidate = MemoryCandidate(
                kind,
                observation.scope,
                observation.workspace_id,
                observation.source_session,
                observation.source_event,
                observation.subject_key,
                text,
                0.8,
                0.9,
                evidence,
                observation.repeat_count,
            )
        except MemoryPolicyError:
            return ()
        return (candidate,)


_EVENT_MAPPING = {
    MemoryEventType.USER_INSTRUCTION: (
        MemoryKind.USER_PREFERENCE,
        MemoryEvidence.EXPLICIT_USER,
    ),
    MemoryEventType.CONFIRMED_DECISION: (
        MemoryKind.ARCHITECTURE_DECISION,
        MemoryEvidence.CONFIRMED_DECISION,
    ),
    MemoryEventType.VERIFIED_FACT: (
        MemoryKind.PROJECT_FACT,
        MemoryEvidence.VERIFIED_TEST,
    ),
    MemoryEventType.REPEATED_FAILURE: (
        MemoryKind.FAILURE_LESSON,
        MemoryEvidence.REPEATED_FAILURE,
    ),
    MemoryEventType.VERIFIED_PROCEDURE: (
        MemoryKind.PROCEDURE,
        MemoryEvidence.CONFIRMED_DECISION,
    ),
    MemoryEventType.TASK_COMPLETED: (
        MemoryKind.TASK_OUTCOME,
        MemoryEvidence.COMPLETED_TASK,
    ),
}
_IGNORED_EVENTS = frozenset(
    {
        MemoryEventType.TEMPORARY_CHAT,
        MemoryEventType.MODEL_SELF_EVALUATION,
        MemoryEventType.TOOL_OUTPUT,
        MemoryEventType.UNVERIFIED_GUESS,
    }
)
_EXPLICIT_MEMORY = re.compile(
    r"^\s*(?:(?:请)?记住|remember(?:\s+that)?)\s*[:：]?\s*(?P<content>.+?)\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _source_text(observation: MemoryObservation) -> str | None:
    if not observation.is_skill_expansion:
        return observation.text
    return observation.user_instruction


def _explicit_memory_content(text: str) -> str | None:
    match = _EXPLICIT_MEMORY.fullmatch(text)
    return match.group("content") if match is not None else None
