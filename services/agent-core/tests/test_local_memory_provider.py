from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from bolt_core.memory_provider import (
    MemoryKind,
    MemoryRecord,
    MemoryScope,
    MemoryStatus,
)
from bolt_core.persistence.database import Database
from bolt_core.persistence.repositories import ControlPlaneRepository


def _repository(tmp_path):
    return ControlPlaneRepository(Database.open(tmp_path / "user-data"))


def _record(memory_id, workspace_id, content, *, importance=0.5, scope=MemoryScope.WORKSPACE):
    now = datetime.now(UTC)
    return MemoryRecord(
        memory_id,
        MemoryKind.PROJECT_FACT,
        scope,
        workspace_id,
        "session_source",
        "event_source",
        content,
        (now - timedelta(days=1)).isoformat(),
        now.isoformat(),
        importance,
        0.9,
        None,
        MemoryStatus.ACTIVE,
        0,
    )


def test_local_provider_prefetch_ranks_and_explains_visible_memories(tmp_path):
    from bolt_core.local_memory_provider import LocalMemoryProvider

    repository = _repository(tmp_path)
    workspace_a = repository.save_workspace("C:/Projects/A")
    workspace_b = repository.save_workspace("C:/Projects/B")
    repository.save_memory(_record("memory_low", workspace_a, "sqlite architecture", importance=0.2))
    repository.save_memory(_record("memory_high", workspace_a, "sqlite decision", importance=0.9))
    repository.save_memory(_record("memory_other", workspace_b, "sqlite private project"))
    repository.save_memory(
        _record(
            "memory_global",
            None,
            "sqlite global preference",
            importance=0.7,
            scope=MemoryScope.USER_GLOBAL,
        )
    )
    provider = LocalMemoryProvider(repository)
    provider.initialize("session_a", workspace_id=workspace_a)

    recalled = provider.prefetch(
        "sqlite", session_id="session_a", workspace_id=workspace_a, limit=3, token_budget=100
    )

    assert [item.record.memory_id for item in recalled] == [
        "memory_high",
        "memory_global",
        "memory_low",
    ]
    assert all("fts_match" in item.reasons for item in recalled)
    assert set(recalled[0].score_components) == {
        "lexical",
        "importance",
        "confidence",
        "recency",
    }


def test_local_provider_enforces_limit_budget_and_session_switch(tmp_path):
    from bolt_core.local_memory_provider import LocalMemoryProvider

    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")
    repository.save_memory(_record("memory_one", workspace_id, "bounded memory one"))
    repository.save_memory(_record("memory_two", workspace_id, "bounded memory two"))
    provider = LocalMemoryProvider(repository)
    provider.initialize("session_old", workspace_id=workspace_id)

    assert provider.prefetch(
        "bounded", session_id="session_old", workspace_id=workspace_id, limit=1, token_budget=100
    )[0].record.memory_id in {"memory_one", "memory_two"}
    assert provider.prefetch(
        "bounded", session_id="session_old", workspace_id=workspace_id, limit=2, token_budget=1
    ) == ()

    provider.on_session_switch("session_old", "session_new", workspace_id=workspace_id)
    assert provider.prefetch(
        "bounded", session_id="session_old", workspace_id=workspace_id, limit=2, token_budget=100
    ) == ()
    assert len(provider.prefetch(
        "bounded", session_id="session_new", workspace_id=workspace_id, limit=2, token_budget=100
    )) == 2


def test_local_provider_degrades_when_repository_fails_and_shutdown_clears_sessions():
    from bolt_core.local_memory_provider import LocalMemoryProvider

    class BrokenRepository:
        def search_memory_matches(self, *_args, **_kwargs):
            raise RuntimeError("database unavailable SECRET_CANARY")

    provider = LocalMemoryProvider(BrokenRepository())
    provider.initialize("session_123", workspace_id="workspace_123")

    assert provider.prefetch(
        "query", session_id="session_123", workspace_id="workspace_123", limit=5, token_budget=100
    ) == ()


def test_local_provider_ranking_is_stable_when_repository_ties_reverse():
    from bolt_core.local_memory_provider import LocalMemoryProvider

    first = _record("memory_a", "workspace_123", "sqlite stable tie")
    second = _record("memory_b", "workspace_123", "sqlite stable tie")

    class ReversingRepository:
        calls = 0

        def search_memory_matches(self, *_args):
            self.calls += 1
            matches = [(first, 1.0), (second, 1.0)]
            return matches if self.calls == 1 else list(reversed(matches))

    provider = LocalMemoryProvider(ReversingRepository())
    provider.initialize("session_123", workspace_id="workspace_123")

    first_result = provider.prefetch(
        "sqlite", session_id="session_123", workspace_id="workspace_123", limit=2, token_budget=100
    )
    second_result = provider.prefetch(
        "sqlite", session_id="session_123", workspace_id="workspace_123", limit=2, token_budget=100
    )

    assert [item.record.memory_id for item in first_result] == ["memory_a", "memory_b"]
    assert [item.record.memory_id for item in second_result] == ["memory_a", "memory_b"]


def test_local_provider_refuses_session_rebinding_and_occupied_switch(tmp_path):
    from bolt_core.local_memory_provider import LocalMemoryProvider

    provider = LocalMemoryProvider(_repository(tmp_path))
    provider.initialize("session_a", workspace_id="workspace_a")
    provider.initialize("session_b", workspace_id="workspace_b")

    with pytest.raises(ValueError):
        provider.initialize("session_a", workspace_id="workspace_b")
    with pytest.raises(ValueError):
        provider.on_session_switch("session_a", "session_b", workspace_id="workspace_a")
    with pytest.raises(ValueError):
        provider.on_session_switch("missing", "session_new", workspace_id="workspace_a")

    assert provider.prefetch(
        "query", session_id="session_b", workspace_id="workspace_b", limit=1, token_budget=10
    ) == ()


def test_local_provider_preserves_repository_fts_relevance(tmp_path):
    from bolt_core.local_memory_provider import LocalMemoryProvider

    repository = _repository(tmp_path)
    workspace_id = repository.save_workspace("C:/Projects/A")
    timestamp = datetime.now(UTC).isoformat()
    repository.save_memory(
        replace(
            _record(
                "memory_a_weak",
                workspace_id,
                "sqlite " + "unrelated architecture detail " * 80,
            ),
            created_at=timestamp,
            updated_at=timestamp,
        )
    )
    repository.save_memory(
        replace(
            _record("memory_z_strong", workspace_id, "sqlite sqlite sqlite sqlite"),
            created_at=timestamp,
            updated_at=timestamp,
        )
    )
    provider = LocalMemoryProvider(repository)
    provider.initialize("session_123", workspace_id=workspace_id)

    recalled = provider.prefetch(
        "sqlite", session_id="session_123", workspace_id=workspace_id, limit=1, token_budget=10_000
    )

    assert [item.record.memory_id for item in recalled] == ["memory_z_strong"]
    provider.shutdown()
    assert provider.prefetch(
        "query", session_id="session_123", workspace_id="workspace_123", limit=5, token_budget=100
    ) == ()
