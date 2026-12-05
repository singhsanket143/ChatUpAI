from __future__ import annotations

from dataclasses import dataclass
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
SourceLanguage = Literal["python", "javascript", "cpp", "other"]
_SOURCE_LANGUAGES = frozenset({"python", "javascript", "cpp", "other"})

_QUESTIONS = [
    {
        "name": "needs_execution",
        "type": "choice",
        "instructions": (
            "Should the latest user message be answered by writing and running code? "
            "Choose execute for a deterministic result that code can produce or check: "
            "program output, a calculation, parsing, data processing, or running a program, "
            "including a follow-up that depends on code already run in this thread. "
            "Predicting what a snippet prints or returns is execute, even if the result could be guessed. "
            "Choose answer only for conversation, opinion, or a question that memory already covers "
            "and that does not need a computed result."
        ),
        "choices": [
            {
                "value": "execute",
                "description": "Write and run code in a sandbox, including to check program output.",
            },
            {
                "value": "answer",
                "description": "Reply from the conversation and memory. No computed result is needed.",
            },
        ],
    },
    {
        "name": "source_language",
        "type": "choice",
        "instructions": (
            "What language is the code in the latest user message written in? "
            "Label the snippet as given. Do not translate it and do not relabel it as Python. "
            "C++ (iostream, cout, cin, #include, int main) is cpp. "
            "JavaScript is javascript. Python is python. "
            "If the message has no source snippet and a calculation still needs code, choose python. "
            "If it is another language, or there is no code to run, choose other."
        ),
        "choices": [
            {"value": "python", "description": "The snippet is Python, or a calculation with no source language."},
            {"value": "javascript", "description": "The snippet is JavaScript."},
            {"value": "cpp", "description": "The snippet is C or C++."},
            {"value": "other", "description": "Another language, or there is no code to run."},
        ],
    },
]

_LANGUAGE_NOTES = {
    "python": 'The source language is Python. Run that code with run_code and language "python". Do not translate it.',
    "javascript": 'The source language is JavaScript. Run that code with run_code and language "javascript". Do not translate it into Python.',
    "cpp": (
        "The source language is C++. Write the user's snippet to a .cpp file unchanged, "
        "compile it with g++, and run the binary. If g++ is missing, install it, then compile. "
        "Do not rewrite the snippet as Python or JavaScript."
    ),
    "other": (
        "Run the user's code in the language it is written in, using write_file and run_command. "
        "Do not rewrite it as Python."
    ),
}

_EXECUTE_PREFIX = "This turn was routed to sandbox execution."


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
        questions=_QUESTIONS,
    )


@dataclass(frozen=True)
class ExecutionDecision:
    choice: ExecutionChoice
    source_language: SourceLanguage


def _answer_by_name(decision: Any) -> dict[str, Any]:
    return {answer.name: answer for answer in decision.answers}


def _required_choice(answers: dict[str, Any], name: str, allowed: frozenset[str]) -> str:
    answer = answers.get(name)
    if answer is None or answer.type == "refusal":
        raise RuntimeError(f"Decisions API refused to choose {name}")
    if answer.type != "choice" or answer.choice not in allowed:
        raise RuntimeError(f"Decisions API returned an unexpected answer for {name}")
    return str(answer.choice)


def decide_execution(
    settings: Settings,
    prior: list[BaseMessage],
    user_message: str,
    *,
    client: OpenAI | None = None,
) -> ExecutionDecision:
    """Ask the Decisions API whether to run code, and in which source language."""
    decision = _create_decision(
        client or _client(settings),
        settings.chat_model,
        _decision_input(prior, user_message),
    )
    if not decision.answers:
        raise RuntimeError("Decisions API returned no answer")
    answers = _answer_by_name(decision)
    choice = _required_choice(answers, "needs_execution", frozenset({"execute", "answer"}))
    language = _required_choice(answers, "source_language", _SOURCE_LANGUAGES)
    return ExecutionDecision(choice=choice, source_language=language)  # type: ignore[arg-type]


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


def _execute_note(source_language: str | None) -> str:
    language_note = _LANGUAGE_NOTES.get(source_language or "", _LANGUAGE_NOTES["other"])
    return (
        f"{_EXECUTE_PREFIX} Compute the result with the sandbox tools and base the reply on their output.\n"
        f"{language_note}\n"
        "If a run fails, read the error and run a fixed version in the same language in the same sandbox.\n"
        "The reply must include the value that came back from the tool.\n"
        "Memory language preferences still control code samples shown to the user. "
        "Execution must use the source language above."
    )


def apply_execution_route(request: Any, decision: str | None, source_language: str | None = None) -> Any:
    if decision == "execute":
        text = _system_text(request.system_message)
        if _EXECUTE_PREFIX in text:
            return request
        combined = f"{text}\n\n{_execute_note(source_language)}".strip()
        return request.override(system_message=SystemMessage(content=combined))
    tools = [tool for tool in request.tools if _tool_name(tool) not in E2B_TOOL_NAMES]
    return request.override(tools=tools)


class ExecutionRouteMiddleware(AgentMiddleware):
    """Keep sandbox tools on the model request only after a decision of execute."""

    def _routed(self, request):
        configurable = get_config().get("configurable") or {}
        return apply_execution_route(
            request,
            configurable.get("execution_decision"),
            configurable.get("source_language"),
        )

    def wrap_model_call(self, request, handler):
        return handler(self._routed(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._routed(request))
