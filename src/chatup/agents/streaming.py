from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph

from chatup.agents.utils import _content, extract_assistant_reply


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


def iter_chat_sse_events(
    agent: CompiledStateGraph,
    user_message: str,
    config: RunnableConfig,
    thread_id: str,
) -> Iterator[str]:
    yield _emit({"type": "start"})
    yield _emit({"type": "status", "message": "Thinking"})

    started_tokens = False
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
                for message in messages:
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
