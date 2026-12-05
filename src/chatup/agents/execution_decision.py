from __future__ import annotations

from typing import Any, Literal

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import BaseMessage, SystemMessage
from langgraph.config import get_config
from langsmith import traceable
from langsmith.wrappers import wrap_openai
from openai import OpenAI

from chatup.agents.e2b_tools import E2B_TOOL_NAMES
from chatup.agents.utils import messages_to_openai_dicts
from chatup.config import Settings

ExecutionChoice = Literal["execute", "answer"]

_QUESTION = {
    "name": "needs_execution",
    "type": "choice",
    "instructions": (
        "Does answering the latest user message correctly require writing and running code "
        "(a calculation, parsing, data processing, or running a program), including a follow-up "
        "that depends on code already run in this thread? "
        "Choose execute when the result should come from running code. "
        "Choose answer when the conversation and memory are enough."
    ),
    "choices": [
        {
            "value": "execute",
            "description": "Write and run code in a sandbox to produce the answer.",
        },
        {
            "value": "answer",
            "description": "Reply from the conversation and memory without running code.",
        },
    ],
}

_EXECUTE_NOTE = """\
This turn was routed to sandbox execution. Compute the result with the sandbox tools and base the reply on their output.
Use run_code for a computed result. Use write_file and run_command for a script, several files, or a shell command.
If a run fails, read the error and run a fixed version in the same sandbox.
The reply must include the value that came back from the tool.
Memory language preferences still control code samples shown to the user. Run the sandbox in one language, Python by default."""


def _decision_input(prior: list[BaseMessage], user_message: str) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for item in messages_to_openai_dicts(prior):
        role = item.get("role")
        content = str(item.get("content") or "").strip()
        if role in {"system", "user", "assistant"} and content:
            items.append({"role": role, "content": content})
    items.append({"role": "user", "content": user_message})
    return items


def _client(settings: Settings) -> OpenAI:
    kwargs: dict[str, str] = {}
    if settings.openai_api_key:
        kwargs["api_key"] = settings.openai_api_key
    return wrap_openai(OpenAI(**kwargs))


def _trace_inputs(inputs: dict) -> dict:
    return {key: value for key, value in inputs.items() if key != "client"}


@traceable(name="execution_decision", run_type="chain", process_inputs=_trace_inputs)
def _create_decision(client: OpenAI, model: str, decision_input: list[dict[str, str]]) -> Any:
    return client.decisions.create(
        model=model,
        input=decision_input,
        questions=[_QUESTION],
    )


def decide_execution(
    settings: Settings,
    prior: list[BaseMessage],
    user_message: str,
    *,
    client: OpenAI | None = None,
) -> ExecutionChoice:
    """Ask the Decisions API whether this turn should run code. Follow the returned choice."""
    decision = _create_decision(
        client or _client(settings),
        settings.chat_model,
        _decision_input(prior, user_message),
    )
    if not decision.answers:
        raise RuntimeError("Decisions API returned no answer")
    answer = decision.answers[0]
    if answer.type == "refusal":
        raise RuntimeError("Decisions API refused to choose whether this turn needs execution")
    if answer.type != "choice" or answer.choice not in {"execute", "answer"}:
        raise RuntimeError(f"Decisions API returned an unexpected answer: {answer.type}")
    return answer.choice


def _tool_name(tool: Any) -> str:
    if isinstance(tool, dict):
        return str(tool.get("name") or "")
    return str(getattr(tool, "name", ""))


def _system_text(system_message: SystemMessage | None) -> str:
    if system_message is None:
        return ""
    content = system_message.content
    if isinstance(content, str):
        return content
    return str(content)


def apply_execution_route(request: Any, decision: str | None) -> Any:
    if decision == "execute":
        text = _system_text(request.system_message)
        if _EXECUTE_NOTE in text:
            return request
        combined = f"{text}\n\n{_EXECUTE_NOTE}".strip()
        return request.override(system_message=SystemMessage(content=combined))
    tools = [tool for tool in request.tools if _tool_name(tool) not in E2B_TOOL_NAMES]
    return request.override(tools=tools)


class ExecutionRouteMiddleware(AgentMiddleware):
    """Keep sandbox tools on the model request only after a decision of execute."""

    def wrap_model_call(self, request, handler):
        decision = (get_config().get("configurable") or {}).get("execution_decision")
        return handler(apply_execution_route(request, decision))

    async def awrap_model_call(self, request, handler):
        decision = (get_config().get("configurable") or {}).get("execution_decision")
        return await handler(apply_execution_route(request, decision))
