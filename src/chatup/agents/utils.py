from __future__ import annotations

import json
from typing import Any

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)


def _content(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif isinstance(block, str):
                parts.append(block)
        return "\n".join(parts)
    return str(content)


def extract_assistant_reply(messages: list[BaseMessage]) -> str:
    """Last non-empty assistant text (skips tool-call-only turns)."""
    for message in reversed(messages):
        if not isinstance(message, AIMessage):
            continue
        text = _content(message).strip()
        if text:
            return text
    return ""


def messages_to_openai_dicts(messages: list[BaseMessage]) -> list[dict[str, Any]]:
    """Convert LangChain chat messages to OpenAI Chat Completions message dicts."""
    output: list[dict[str, Any]] = []

    for message in messages:
        if isinstance(message, SystemMessage):
            output.append({"role": "system", "content": _content(message)})
        elif isinstance(message, HumanMessage):
            output.append({"role": "user", "content": _content(message)})
        elif isinstance(message, AIMessage):
            item: dict[str, Any] = {"role": "assistant", "content": _content(message)}
            output.append(item)
        elif isinstance(message, ToolMessage):
            output.append(
                {
                    "role": "tool",
                    "content": _content(message),
                    "tool_call_id": message.tool_call_id,
                }
            )
        else:
            raise TypeError(
                f"Unsupported message type for OpenAI conversion: {type(message).__name__}"
            )

    return output


def checkpoint_messages_to_chat(messages: list[BaseMessage]) -> list[dict[str, str]]:
    output: list[dict[str, str]] = []

    for message in messages:
        if isinstance(message, HumanMessage):
            text = _content(message) 
            if text.strip():
                output.append({
                    "role": "user",
                    "content": text,
                })
        elif isinstance(message, AIMessage):
            text = _content(message)
            if text.strip():
                output.append({
                    "role": "assistant",
                    "content": text,
                })
    return output