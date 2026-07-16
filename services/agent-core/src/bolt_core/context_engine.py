"""Model-aware context compaction with durable lease and snapshot commit."""

import json
from collections.abc import Callable

from bolt_core.context_budget import ContextBudget
from bolt_core.context_compressor import ContextBudgetExceededError
from bolt_core.conversation import ConversationMessage

_DEFAULT_LEASE_TTL_MS = 60_000


class ContextEngine:
    def __init__(
        self,
        repository,
        memory_provider,
        compressor,
        clock_ms: Callable[[], int],
    ) -> None:
        self._repository = repository
        self._memory_provider = memory_provider
        self._compressor = compressor
        self._clock_ms = clock_ms

    def compact_if_needed(
        self,
        session_id: str,
        owner_id: str,
        messages: list[ConversationMessage],
        budget: ContextBudget,
    ) -> list[ConversationMessage]:
        context_used = min(_estimated_tokens(messages), budget.context_window)
        if not budget.should_compact(context_used):
            return messages
        now = self._clock_ms()
        lease = self._repository.acquire_context_lease(
            session_id, owner_id, now, _DEFAULT_LEASE_TTL_MS
        )
        try:
            try:
                active_revision = self._repository.load_active_context_snapshot(
                    session_id
                )["revision"]
            except KeyError:
                active_revision = None
            serialized_messages = [message.to_dict() for message in messages]
            self._memory_provider.before_compaction(
                serialized_messages, session_id=session_id
            )
            target = max(1, min(budget.input_limit, budget.trigger_tokens * 2 // 3))
            compressed = self._compressor.compress(messages, target)
            if _estimated_tokens(compressed) > budget.input_limit:
                raise ContextBudgetExceededError("compressed context exceeds input limit")
            commit_now = self._clock_ms()
            self._repository.commit_context_snapshot(
                session_id,
                owner_id,
                lease["revision"],
                commit_now,
                active_revision,
                {
                    "messages": [message.to_dict() for message in compressed],
                    "source_message_count": len(messages),
                    "context_window": budget.context_window,
                    "input_limit": budget.input_limit,
                },
            )
            return compressed
        except BaseException:
            try:
                self._repository.release_context_lease(
                    session_id, owner_id, lease["revision"]
                )
            except Exception:
                pass
            raise


def _estimated_tokens(messages: list[ConversationMessage]) -> int:
    text = json.dumps(
        [message.to_dict() for message in messages],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    return (len(text) + 3) // 4
