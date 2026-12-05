from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, RemoveMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph

from chatup.agents.utils import (
    _content,
    extract_assistant_reply,
    extract_compaction_summary,
    is_summarization_message,
)


def _emit(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"


def _args_summary(args: Any) -> str:
    if args is None:
        return ""
    if isinstance(args, str):
        return args
    try:
        return json.dumps(args, ensure_ascii=False)
    except TypeError:
        return str(args)


def _e2b_status_event(config: RunnableConfig) -> dict[str, Any] | None:
    configurable = config.get("configurable") or {}
    decision = configurable.get("execution_decision")
    if decision == "execute":
        language = configurable.get("source_language") or "code"
        return {"type": "e2b_status", "enabled": True, "message": f"Sandbox execution ({language})"}
    if decision == "answer":
        return {"type": "e2b_status", "enabled": False, "message": "No sandbox"}
    return None


def iter_chat_sse_events(
    agent: CompiledStateGraph,
    user_message: str,
    config: RunnableConfig,
    thread_id: str,
) -> Iterator[str]:
    yield _emit({"type": "start"})
    status = _e2b_status_event(config)
    if status is not None:
        yield _emit(status)
    yield _emit({"type": "status", "message": "Thinking"})

    started_tokens = False
    prior = (agent.get_state(config).values or {}).get("messages") or []
    message_count = len(prior) + 1
    try:
        for mode, data in agent.stream(
            {"messages": [{"role": "user", "content": user_message}]},
            config=config,
            stream_mode=["messages", "updates"],
        ):
            if mode == "messages":
                message, _meta = data
                if not isinstance(message, AIMessageChunk):
                    continue
                text = _content(message)
                if not text:
                    continue
                if not started_tokens:
                    started_tokens = True
                    yield _emit({"type": "token_start"})
                yield _emit({"type": "token", "content": text})
                continue

            if mode != "updates" or not isinstance(data, dict):
                continue
            for update in data.values():
                messages = (update or {}).get("messages") or []
                if not isinstance(messages, list):
                    messages = [messages]
                kept = [message for message in messages if not isinstance(message, RemoveMessage)]
                if any(isinstance(message, RemoveMessage) for message in messages) and any(
                    is_summarization_message(message) for message in kept
                ):
                    summary = extract_compaction_summary(kept) or ""
                    yield _emit(
                        {
                            "type": "compaction",
                            "trigger": "auto",
                            "messages_before": message_count,
                            "messages_after": len(kept),
                            "summary_preview": summary[:240] or None,
                        }
                    )
                    message_count = len(kept)
                    continue

                message_count += len(kept)
                for message in kept:
                    if isinstance(message, AIMessage):
                        for call in message.tool_calls or []:
                            yield _emit(
                                {
                                    "type": "tool_call",
                                    "name": call.get("name") or "",
                                    "args_summary": _args_summary(call.get("args")),
                                }
                            )
                    elif isinstance(message, ToolMessage):
                        yield _emit(
                            {
                                "type": "tool_result",
                                "name": message.name or "",
                                "preview": _content(message),
                            }
                        )

        snapshot = agent.get_state(config)
        messages = (snapshot.values or {}).get("messages") or []
        yield _emit(
            {
                "type": "done",
                "reply": extract_assistant_reply(messages),
                "thread_id": thread_id,
            }
        )
    except Exception as exc:
        yield _emit({"type": "error", "message": str(exc)})
