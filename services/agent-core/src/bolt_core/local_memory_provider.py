"""Local SQLite-backed implementation of Bolt's memory provider contract."""

from __future__ import annotations

from datetime import UTC, datetime
import math
import sqlite3
from typing import Mapping, Sequence

from bolt_core.memory_provider import MemoryProvider, MemoryRecall, MemoryRecord
from bolt_core.persistence.models import validate_identifier


class LocalMemoryProvider(MemoryProvider):
    def __init__(self, repository) -> None:
        self._repository = repository
        self._sessions: dict[str, str | None] = {}

    def initialize(self, session_id: str, *, workspace_id: str | None) -> None:
        _validate_session(session_id, workspace_id)
        existing = self._sessions.get(session_id, _MISSING)
        if existing is not _MISSING and existing != workspace_id:
            raise ValueError("memory session is already bound")
        self._sessions[session_id] = workspace_id

    def prefetch(
        self,
        query: str,
        *,
        session_id: str,
        workspace_id: str | None,
        limit: int,
        token_budget: int,
    ) -> Sequence[MemoryRecall]:
        if (
            self._sessions.get(session_id, _MISSING) != workspace_id
            or type(limit) is not int
            or not 0 < limit <= 100
            or type(token_budget) is not int
            or token_budget <= 0
        ):
            return ()
        try:
            matches = self._repository.search_memory_matches(
                query, workspace_id, min(100, max(limit * 3, limit))
            )
        except (RuntimeError, ValueError, sqlite3.Error):
            return ()
        ranked = _rank(matches, workspace_id)
        selected: list[MemoryRecall] = []
        used_tokens = 0
        for recall in ranked:
            cost = _estimated_tokens(recall.record.content)
            if used_tokens + cost > token_budget:
                continue
            selected.append(recall)
            used_tokens += cost
            if len(selected) == limit:
                break
        return tuple(selected)

    def sync_turn(
        self,
        user_message: str,
        assistant_message: str,
        *,
        session_id: str,
        tool_events: Sequence[Mapping[str, object]] = (),
    ) -> None:
        return None

    def before_compaction(
        self, messages: Sequence[Mapping[str, object]], *, session_id: str
    ) -> None:
        return None

    def on_session_end(
        self, messages: Sequence[Mapping[str, object]], *, session_id: str
    ) -> None:
        self._sessions.pop(session_id, None)

    def on_delegation(
        self,
        task: str,
        result: str,
        *,
        session_id: str,
        child_session_id: str,
    ) -> None:
        return None

    def on_session_switch(
        self,
        previous_session_id: str,
        session_id: str,
        *,
        workspace_id: str | None,
    ) -> None:
        _validate_session(session_id, workspace_id)
        previous_workspace = self._sessions.get(previous_session_id, _MISSING)
        if previous_workspace is _MISSING or previous_workspace != workspace_id:
            raise ValueError("memory session switch is invalid")
        target_workspace = self._sessions.get(session_id, _MISSING)
        if session_id != previous_session_id and target_workspace is not _MISSING:
            raise ValueError("memory session target is occupied")
        self._sessions.pop(previous_session_id, None)
        self._sessions[session_id] = workspace_id

    def shutdown(self) -> None:
        self._sessions.clear()


def _rank(
    matches: Sequence[tuple[MemoryRecord, float]], workspace_id: str | None
) -> list[MemoryRecall]:
    now = datetime.now(UTC)
    recalled: list[MemoryRecall] = []
    for record, lexical in matches:
        age_days = max(0.0, (now - datetime.fromisoformat(record.updated_at)).total_seconds() / 86400)
        recency = 1 / (1 + age_days / 30)
        components = {
            "lexical": lexical,
            "importance": record.importance,
            "confidence": record.confidence,
            "recency": recency,
        }
        score = (
            0.35 * lexical
            + 0.30 * record.importance
            + 0.20 * record.confidence
            + 0.15 * recency
        )
        scope_reason = "workspace_match" if record.workspace_id == workspace_id else "user_global"
        recalled.append(
            MemoryRecall(record, score, ("fts_match", scope_reason), components)
        )
    return sorted(recalled, key=lambda item: (-round(item.score, 9), item.record.memory_id))


def _estimated_tokens(content: str) -> int:
    return max(1, math.ceil(len(content.encode("utf-8")) / 4))


def _validate_session(session_id: str, workspace_id: str | None) -> None:
    validate_identifier(session_id)
    if workspace_id is not None:
        validate_identifier(workspace_id)


_MISSING = object()
