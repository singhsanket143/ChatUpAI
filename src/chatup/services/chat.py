from __future__ import annotations

import json
from collections.abc import Iterator

from psycopg_pool import ConnectionPool

from chatup.agents.runtime import AppRuntime
from chatup.agents.streaming import iter_chat_sse_events
from chatup.repositories import touch_thread
from chatup.services.threads import assert_thread_belongs_to_user


def chat_once(
    pool: ConnectionPool,
    runtime: AppRuntime,
    user_id: str,
    thread_id: str,
    message: str,
) -> tuple[str, str]:
    assert_thread_belongs_to_user(pool, user_id, thread_id)
    reply, _ = runtime.chat(user_id, thread_id, message)
    return reply, thread_id


def chat_stream(
    pool: ConnectionPool,
    runtime: AppRuntime,
    user_id: str,
    thread_id: str,
    message: str,
) -> Iterator[str]:
    assert_thread_belongs_to_user(pool, user_id, thread_id)

    def events() -> Iterator[str]:
        try:
            config = runtime.prepare_turn(user_id, thread_id, message)
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'message': str(exc)}, ensure_ascii=False)}\n\n"
            return
        yield from iter_chat_sse_events(
            runtime.agent,
            user_message=message,
            config=config,
            thread_id=thread_id,
        )
        snapshot = runtime.agent.get_state(config)
        messages = (snapshot.values or {}).get("messages") or []
        runtime.memory.schedule_background(messages, config)
        touch_thread(pool, thread_id)

    return events()


def get_thread_messages(
    pool: ConnectionPool,
    runtime: AppRuntime,
    user_id: str,
    thread_id: str,
) -> list[dict[str, str]]:
    assert_thread_belongs_to_user(pool, user_id, thread_id)
    return runtime.get_chat_history(user_id, thread_id)


def get_thread_compaction(
    pool: ConnectionPool,
    runtime: AppRuntime,
    user_id: str,
    thread_id: str,
) -> dict:
    assert_thread_belongs_to_user(pool, user_id, thread_id)
    summary = runtime.get_compaction_summary(user_id, thread_id)
    return {
        "thread_id": thread_id,
        "has_compaction": summary is not None,
        "summary": summary,
    }


def compact_thread_history(
    pool: ConnectionPool,
    runtime: AppRuntime,
    user_id: str,
    thread_id: str,
) -> dict:
    assert_thread_belongs_to_user(pool, user_id, thread_id)
    result = runtime.compact_thread(user_id, thread_id)
    if result["compacted"]:
        touch_thread(pool, thread_id)
    return result