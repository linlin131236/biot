from bolt_core.harness import Harness
from bolt_core.persistence.database import Database
from bolt_core.persistence.repositories import ControlPlaneRepository


class _RecordingMemoryProvider:
    def __init__(self):
        self.sessions = {}

    def initialize(self, session_id, *, workspace_id):
        self.sessions[session_id] = workspace_id

    def before_compaction(self, messages, *, session_id):
        assert session_id in self.sessions


def test_persistent_harness_wires_context_repository_and_runtime_memory_session(
    tmp_path, monkeypatch
):
    import bolt_core.harness as harness_module

    provider = _RecordingMemoryProvider()
    monkeypatch.setattr(harness_module, "LocalMemoryProvider", lambda repository: provider)
    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))

    harness = Harness(str(tmp_path / "workspace"), persistence=repository)
    run = harness.create_run("goal")

    assert harness.agent_loop.context_repository is repository
    assert harness.agent_loop.memory_provider is provider
    assert provider.sessions == {run.id: harness._workspace_id}


def test_rebuilt_harness_rebinds_restored_runtime_to_memory_provider(tmp_path, monkeypatch):
    import bolt_core.harness as harness_module

    repository = ControlPlaneRepository(Database.open(tmp_path / "user-data"))
    first_provider = _RecordingMemoryProvider()
    monkeypatch.setattr(
        harness_module, "LocalMemoryProvider", lambda repository: first_provider
    )
    first = Harness(str(tmp_path / "workspace"), persistence=repository)
    run = first.create_run("goal")

    restored_provider = _RecordingMemoryProvider()
    monkeypatch.setattr(
        harness_module, "LocalMemoryProvider", lambda repository: restored_provider
    )
    rebuilt = Harness(str(tmp_path / "workspace"), persistence=repository)

    assert run.id in rebuilt.runs
    assert restored_provider.sessions == {run.id: rebuilt._workspace_id}
