from __future__ import annotations

from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from langchain_core.messages import BaseMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.postgres import PostgresStore


from chatup.agents.build import build_agent, build_summarization_middleware
from chatup.agents.e2b_tools import kill_sandboxes
from chatup.agents.execution_decision import decide_execution
from chatup.agents.memory_runtime import MemoryRuntime, build_memory_runtime, build_store
from chatup.agents.utils import (
    checkpoint_messages_to_chat,
    extract_assistant_reply,
    extract_compaction_summary,
)
from chatup.config import Settings

_MEMORY_SEARCH_LIMIT = 50
_MEMORY_BUCKETS: tuple[tuple[str, str], ...] = (
    ("semantic", "semantic"),
    ("episodes", "episodic"),
    ("profile", "profile"),
    ("procedural", "procedural"),
)


@dataclass
class AppRuntime:
    settings: Settings
    checkpointer: PostgresSaver
    agent: CompiledStateGraph
    store: PostgresStore
    memory: MemoryRuntime = field(repr=False)
    sandbox_ids: dict[str, str] = field(default_factory=dict, repr=False)
    _checkpointer_cm: AbstractContextManager[PostgresSaver] | None = field(
        default=None,
        repr=False,
    )
    _store_cm: AbstractContextManager[PostgresStore] | None = field(
        default=None,
        repr=False,
    )

    def chat(self, user_id: str, thread_id: str, user_message: str) -> tuple[str, list[BaseMessage]]:
        config = self.prepare_turn(user_id, thread_id, user_message)
        self.agent.invoke(
            {"messages": [{"role": "user", "content": user_message}]},
            config=config,
        )
        snapshot = self.agent.get_state(config)
        messages = (snapshot.values or {}).get("messages") or []
        self.memory.schedule_background(messages, config)
        return extract_assistant_reply(messages), messages

    def get_chat_history(self, user_id: str, thread_id: str) -> list[dict[str, str]]:
        config = self._chat_config(user_id, thread_id)
        snapshot = self.agent.get_state(config)
        messages = (snapshot.values or {}).get("messages") or []
        return checkpoint_messages_to_chat(messages)

    def get_compaction_summary(self, user_id: str, thread_id: str) -> str | None:
        config = self._chat_config(user_id, thread_id)
        snapshot = self.agent.get_state(config)
        messages = (snapshot.values or {}).get("messages") or []
        return extract_compaction_summary(messages)

    def compact_thread(self, user_id: str, thread_id: str) -> dict:
        config = self._chat_config(user_id, thread_id)
        snapshot = self.agent.get_state(config)
        messages = (snapshot.values or {}).get("messages") or []
        messages_before = len(messages)
        middleware = build_summarization_middleware(self.settings, manual=True)
        update = middleware.before_model({"messages": messages}, runtime=None)
        if update is None:
            return {
                "thread_id": thread_id,
                "compacted": False,
                "trigger": "manual",
                "messages_before": messages_before,
                "messages_after": messages_before,
                "summary_preview": "",
                "summary": "",
                "detail": "Nothing to compact yet.",
            }
        self.agent.update_state(config, update)
        after = (self.agent.get_state(config).values or {}).get("messages") or []
        summary = extract_compaction_summary(after) or ""
        return {
            "thread_id": thread_id,
            "compacted": True,
            "trigger": "manual",
            "messages_before": messages_before,
            "messages_after": len(after),
            "summary_preview": summary[:240],
            "summary": summary,
            "detail": "",
        }

    def list_memories(
        self,
        user_id: str,
        *,
        limit: int = _MEMORY_SEARCH_LIMIT,
    ) -> dict[str, list[dict]]:
        output: dict[str, list[dict]] = {}
        for bucket, segment in _MEMORY_BUCKETS:
            namespace = ("users", user_id, segment)
            items = self.store.search(namespace, limit=limit)
            output[bucket] = [item.dict() for item in items]
        return output

    def list_memories_by_type(
        self,
        user_id: str,
        memory_type: str,
        *,
        limit: int = _MEMORY_SEARCH_LIMIT,
    ) -> list[dict]:
        segment_by_bucket = dict(_MEMORY_BUCKETS)
        segment = segment_by_bucket.get(memory_type)
        if segment is None:
            raise ValueError(
                f"Unknown memory type {memory_type!r}; expected one of: "
                f"{', '.join(segment_by_bucket)}"
            )
        namespace = ("users", user_id, segment)
        items = self.store.search(namespace, limit=limit)
        return [item.dict() for item in items]

    def prepare_turn(self, user_id: str, thread_id: str, user_message: str) -> RunnableConfig:
        config = self._chat_config(user_id, thread_id)
        if not self.settings.e2b_api_key:
            return config
        prior = (self.agent.get_state(config).values or {}).get("messages") or []
        decision = decide_execution(self.settings, prior, user_message)
        config["configurable"]["execution_decision"] = decision.choice
        config["configurable"]["source_language"] = decision.source_language
        return config

    def _chat_config(self, user_id: str, thread_id: str) -> RunnableConfig:
        return {
            "configurable": {
                "thread_id": thread_id,
                "langgraph_user_id": user_id,
                "user_id": user_id,
            },
        }

    def close(self) -> None:
        kill_sandboxes(self.settings, self.sandbox_ids)
        if self._checkpointer_cm is not None:
            self._checkpointer_cm.__exit__(None, None, None)
            self._checkpointer_cm = None
        if self._store_cm is not None:
            self._store_cm.__exit__(None, None, None)
            self._store_cm = None


def create_app_runtime(settings: Settings) -> AppRuntime:
    store, store_cm = build_store(settings)
    checkpointer_cm = PostgresSaver.from_conn_string(settings.database_url)
    checkpointer = checkpointer_cm.__enter__()
    checkpointer.setup()
    memory = build_memory_runtime(settings, store)
    sandbox_ids: dict[str, str] = {}
    agent = build_agent(settings, store, checkpointer, sandbox_ids)
    return AppRuntime(
        settings=settings,
        checkpointer=checkpointer,
        agent=agent,
        _checkpointer_cm=checkpointer_cm,
        _store_cm=store_cm,
        store=store,
        memory=memory,
        sandbox_ids=sandbox_ids,
    )