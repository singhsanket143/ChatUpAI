from __future__ import annotations

from langchain.agents import create_agent
from langchain.agents.middleware import SummarizationMiddleware
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.store.postgres import PostgresStore
from langmem import create_manage_memory_tool, create_search_memory_tool


from chatup.agents.e2b_tools import build_e2b_tools
from chatup.agents.execution_decision import ExecutionRouteMiddleware
from chatup.config import Settings

_USER_MEMORY_NS = ("users", "{langgraph_user_id}")

_SEARCH_TOOLS: tuple[tuple[str, str, str], ...] = (
    (
        "semantic",
        "search_semantic_memory",
        "Search durable facts and preferences (allergies, pets, coding language prefs, etc.).",
    ),
    (
        "profile",
        "search_profile_memory",
        "Search user profile fields (name, location, occupation, interests, notes).",
    ),
    (
        "episodic",
        "search_episodic_memory",
        "Search past episodes and situations the user shared.",
    ),
    (
        "procedural",
        "search_procedural_memory",
        "Search how you should behave or format replies for this user.",
    ),
)

_CHAT_SYSTEM_PROMPT = """\
You are ChatUp, a helpful assistant with long-term memory scoped per user (langgraph_user_id). \
Chat history is per-thread only; durable user preferences and facts live in memory tools.

Before you answer ANY user message, you MUST:
1. Call search_procedural_memory (how to format and behave for this user).
2. Call search_profile_memory and search_semantic_memory (stable prefs, constraints, identity).
3. If the question may depend on past situations, also call search_episodic_memory.

Use several short queries if needed (e.g. "coding language preferences", "communication style", \
"allergies", "pets"). Do not skip memory search for "general" or tutorial questions—preferences \
still apply (e.g. which languages to use for code, bullet vs prose, tone).

Then answer in a way that follows what you retrieved. If memory mentions languages for code samples, \
include every preferred language—never default to a single language (e.g. Python only) unless memory \
says so. If nothing relevant is found, say so briefly and answer; if the user states a new preference, \
use manage_semantic_memory when appropriate."""


def build_summarization_middleware(
    settings: Settings,
    *,
    manual: bool = False,
) -> SummarizationMiddleware:
    keep = settings.compaction_keep_messages
    if manual:
        trigger: tuple | list = ("messages", keep + 1)
    else:
        trigger = [
            ("messages", settings.compaction_trigger_messages),
            ("tokens", settings.compaction_trigger_tokens),
        ]
    return SummarizationMiddleware(
        settings.summarization_model,
        trigger=trigger,
        keep=("messages", keep),
    )


def build_agent(
    settings: Settings,
    store: PostgresStore,
    checkpointer: PostgresSaver,
    sandbox_ids: dict[str, str],
) -> CompiledStateGraph:
    tools: list = [
        create_manage_memory_tool(
            (*_USER_MEMORY_NS, "semantic"),
            name="manage_semantic_memory",
        ),
    ]
    for segment, tool_name, tool_instructions in _SEARCH_TOOLS:
        tools.append(
            create_search_memory_tool(
                (*_USER_MEMORY_NS, segment),
                name=tool_name,
                instructions=tool_instructions,
            )
        )
    if settings.e2b_api_key:
        tools.extend(build_e2b_tools(settings, sandbox_ids))
    middleware = [ExecutionRouteMiddleware()]
    if settings.compaction_auto_enabled:
        middleware.append(build_summarization_middleware(settings))
    return create_agent(
        settings.chat_model,
        tools=tools,
        system_prompt=_CHAT_SYSTEM_PROMPT,
        middleware=middleware,
        store=store,
        checkpointer=checkpointer,
    ).with_config({"recursion_limit": 50})