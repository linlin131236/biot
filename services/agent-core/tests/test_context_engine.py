import pytest

from bolt_core.context_budget import ContextBudget
from bolt_core.context_compressor import ContextBudgetExceededError
from bolt_core.conversation import ConversationMessage
from bolt_core.persistence.database import Database
from bolt_core.persistence.errors import PersistenceConflictError
from bolt_core.persistence.repositories import ControlPlaneRepository


def _repository(tmp_path):
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    workspace_id = repository.save_workspace("C:/Projects/ContextEngine")
    repository.create_runtime_task(
        "task_run_123", workspace_id, "run_123", "bolt-native", "external_123", {}
    )
    return repository


class _MemoryObserver:
    def __init__(self, events, error=None):
        self.events = events
        self.error = error

    def before_compaction(self, messages, *, session_id):
        self.events.append(("memory", session_id, len(messages)))
        if self.error is not None:
            raise self.error


class _Compressor:
    def __init__(self, events, result=None, error=None):
        self.events = events
        self.result = result
        self.error = error

    def compress(self, messages, budget):
        self.events.append(("compress", budget))
        if self.error is not None:
            raise self.error
        return self.result or messages[:1]


def test_context_engine_skips_below_trigger_without_lease_or_memory_callback(tmp_path):
    from bolt_core.context_engine import ContextEngine

    repository = _repository(tmp_path)
    events = []
    messages = [ConversationMessage("user", "short")]
    engine = ContextEngine(
        repository, _MemoryObserver(events), _Compressor(events), lambda: 1_000
    )

    result = engine.compact_if_needed(
        "run_123", "owner_a", messages, ContextBudget(1_000, 100, 100, 0.70)
    )

    assert result is messages
    assert events == []
    with pytest.raises(KeyError):
        repository.load_active_context_snapshot("run_123")


def test_context_engine_notifies_memory_then_atomically_persists_compaction(tmp_path):
    from bolt_core.context_engine import ContextEngine

    repository = _repository(tmp_path)
    events = []
    messages = [ConversationMessage("user", "x" * 1_500) for _ in range(2)]
    compressed = [ConversationMessage("user", "bounded summary")]
    engine = ContextEngine(
        repository, _MemoryObserver(events), _Compressor(events, compressed), lambda: 1_000
    )

    result = engine.compact_if_needed(
        "run_123", "owner_a", messages, ContextBudget(1_000, 100, 100, 0.70)
    )

    assert result == compressed
    assert [event[0] for event in events] == ["memory", "compress"]
    snapshot = repository.load_active_context_snapshot("run_123")
    assert snapshot["payload"]["messages"] == [compressed[0].to_dict()]
    assert snapshot["payload"]["source_message_count"] == 2


@pytest.mark.parametrize("failure_stage", ["memory", "compress", "snapshot"])
def test_context_engine_failure_keeps_old_snapshot_and_releases_lease(
    tmp_path, failure_stage
):
    from bolt_core.context_engine import ContextEngine

    repository = _repository(tmp_path)
    old_lease = repository.acquire_context_lease("run_123", "seed", 500, 100)
    old = repository.commit_context_snapshot(
        "run_123", "seed", old_lease["revision"], 550, None,
        {"messages": [{"role": "user", "content": "old"}]},
    )
    events = []
    memory_error = RuntimeError("memory failed") if failure_stage == "memory" else None
    compressor_error = RuntimeError("compress failed") if failure_stage == "compress" else None
    result = [ConversationMessage("user", "apiKey=C4N4RY7D83CBB5XX")]
    if failure_stage != "snapshot":
        result = [ConversationMessage("user", "safe summary")]
    engine = ContextEngine(
        repository,
        _MemoryObserver(events, memory_error),
        _Compressor(events, result, compressor_error),
        lambda: 1_000,
    )
    messages = [ConversationMessage("user", "x" * 3_000)]

    with pytest.raises((RuntimeError, ValueError)):
        engine.compact_if_needed(
            "run_123", "owner_a", messages, ContextBudget(1_000, 100, 100, 0.70)
        )

    assert repository.load_active_context_snapshot("run_123") == old
    recovered = repository.acquire_context_lease("run_123", "owner_b", 1_000, 100)
    assert recovered["owner_id"] == "owner_b"


def test_context_engine_rechecks_clock_after_slow_compaction(tmp_path):
    from bolt_core.context_engine import ContextEngine

    repository = _repository(tmp_path)
    times = iter([1_000, 61_001])
    engine = ContextEngine(
        repository,
        _MemoryObserver([]),
        _Compressor([], [ConversationMessage("user", "summary")]),
        lambda: next(times),
    )

    with pytest.raises(PersistenceConflictError):
        engine.compact_if_needed(
            "run_123",
            "owner_a",
            [ConversationMessage("user", "x" * 3_000)],
            ContextBudget(1_000, 100, 100, 0.70),
        )

    with pytest.raises(KeyError):
        repository.load_active_context_snapshot("run_123")


def test_context_engine_compacts_context_that_already_exceeds_model_window(tmp_path):
    from bolt_core.context_engine import ContextEngine

    repository = _repository(tmp_path)
    events = []
    summary = [ConversationMessage("user", "bounded")]
    engine = ContextEngine(
        repository, _MemoryObserver(events), _Compressor(events, summary), lambda: 1_000
    )

    result = engine.compact_if_needed(
        "run_123",
        "owner_a",
        [ConversationMessage("user", "x" * 5_000)],
        ContextBudget(1_000, 100, 100, 0.70),
    )

    assert result == summary
    assert [event[0] for event in events] == ["memory", "compress"]
    assert repository.load_active_context_snapshot("run_123")["payload"][
        "messages"
    ] == [summary[0].to_dict()]


def test_context_engine_rejects_oversized_compressor_result_without_snapshot(tmp_path):
    from bolt_core.context_engine import ContextEngine

    repository = _repository(tmp_path)
    engine = ContextEngine(
        repository,
        _MemoryObserver([]),
        _Compressor([], [ConversationMessage("user", "y" * 5_000)]),
        lambda: 1_000,
    )

    with pytest.raises(ContextBudgetExceededError):
        engine.compact_if_needed(
            "run_123",
            "owner_a",
            [ConversationMessage("user", "x" * 5_000)],
            ContextBudget(1_000, 100, 100, 0.70),
        )

    with pytest.raises(KeyError):
        repository.load_active_context_snapshot("run_123")
    assert repository.acquire_context_lease(
        "run_123", "owner_b", 1_000, 100
    )["owner_id"] == "owner_b"


def test_context_engine_allows_compressor_result_at_exact_input_limit(tmp_path):
    from bolt_core.context_engine import ContextEngine, _estimated_tokens

    repository = _repository(tmp_path)
    budget = ContextBudget(1_000, 100, 100, 0.70)
    compressed = None
    for size in range(1, budget.input_limit * 4 + 1):
        candidate = [ConversationMessage("user", "y" * size)]
        if _estimated_tokens(candidate) == budget.input_limit:
            compressed = candidate
            break
    assert compressed is not None

    engine = ContextEngine(
        repository,
        _MemoryObserver([]),
        _Compressor([], compressed),
        lambda: 1_000,
    )

    result = engine.compact_if_needed(
        "run_123",
        "owner_a",
        [ConversationMessage("user", "x" * 5_000)],
        budget,
    )

    assert result == compressed
    assert repository.load_active_context_snapshot("run_123")["payload"][
        "messages"
    ] == [compressed[0].to_dict()]
