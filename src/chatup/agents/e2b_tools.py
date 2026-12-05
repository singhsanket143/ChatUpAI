from __future__ import annotations

from collections.abc import Callable
from typing import Any

from e2b.exceptions import (
    NotFoundException,
    SandboxNotFoundException,
    SandboxNotRunningException,
    TimeoutException,
)
from e2b.sandbox.commands.command_handle import CommandExitException
from e2b_code_interpreter import Sandbox
from langchain.tools import ToolRuntime, tool

from chatup.config import Settings

_ALLOWED_LANGUAGES = frozenset({"python", "javascript"})
_MAX_OUTPUT_CHARS = 8_000
_DEAD_SANDBOX = (
    SandboxNotFoundException,
    SandboxNotRunningException,
    NotFoundException,
)
E2B_TOOL_NAMES = frozenset(
    {"run_code", "run_command", "write_file", "read_file", "list_files"}
)


def _clip(text: str) -> str:
    if len(text) <= _MAX_OUTPUT_CHARS:
        return text
    omitted = len(text) - _MAX_OUTPUT_CHARS
    return f"{text[:_MAX_OUTPUT_CHARS]}\n...[truncated {omitted} characters]"


def _section(label: str, body: str | None) -> str | None:
    if body is None:
        return None
    text = str(body).strip()
    if not text:
        return None
    return f"{label}:\n{text}"


def format_execution(execution: Any) -> str:
    logs = execution.logs
    stdout = "".join(logs.stdout or [])
    stderr = "".join(logs.stderr or [])
    parts = [
        part
        for part in (
            _section("stdout", stdout),
            _section("stderr", stderr),
            _section("result", getattr(execution, "text", None)),
        )
        if part
    ]
    error = execution.error
    if error is not None:
        parts.append(
            f"error:\n{error.name}: {error.value}\n{error.traceback}".rstrip()
        )
    if not parts:
        return "Code ran with no output."
    return _clip("\n".join(parts))


def format_command(result: Any) -> str:
    parts = [f"exit_code: {result.exit_code}"]
    for part in (
        _section("stdout", result.stdout),
        _section("stderr", result.stderr),
        _section("error", getattr(result, "error", None)),
    ):
        if part:
            parts.append(part)
    return _clip("\n".join(parts))


def _thread_id(runtime: ToolRuntime) -> str:
    configurable = (runtime.config or {}).get("configurable") or {}
    thread_id = configurable.get("thread_id")
    if not thread_id:
        raise ValueError("thread_id is missing from the run config")
    return str(thread_id)


def open_sandbox(
    settings: Settings,
    sandbox_ids: dict[str, str],
    thread_id: str,
) -> Sandbox:
    """Reconnect to the thread's sandbox, or create one and store its id."""
    sandbox_id = sandbox_ids.get(thread_id)
    api_key = settings.e2b_api_key or None
    if sandbox_id:
        try:
            return Sandbox.connect(
                sandbox_id,
                timeout=settings.e2b_sandbox_timeout_seconds,
                api_key=api_key,
            )
        except _DEAD_SANDBOX:
            sandbox_ids.pop(thread_id, None)
    if not settings.e2b_api_key:
        raise RuntimeError("E2B_API_KEY is not set")
    sandbox = Sandbox.create(
        api_key=settings.e2b_api_key,
        timeout=settings.e2b_sandbox_timeout_seconds,
        metadata={"thread_id": thread_id},
    )
    sandbox_ids[thread_id] = sandbox.sandbox_id
    return sandbox


def use_sandbox(
    settings: Settings,
    sandbox_ids: dict[str, str],
    thread_id: str,
    fn: Callable[[Sandbox], Any],
) -> Any:
    try:
        return fn(open_sandbox(settings, sandbox_ids, thread_id))
    except _DEAD_SANDBOX:
        sandbox_ids.pop(thread_id, None)
        return fn(open_sandbox(settings, sandbox_ids, thread_id))


def kill_sandboxes(settings: Settings, sandbox_ids: dict[str, str]) -> None:
    ids = list(sandbox_ids.values())
    sandbox_ids.clear()
    if not settings.e2b_api_key:
        return
    for sandbox_id in ids:
        try:
            Sandbox.kill(sandbox_id, api_key=settings.e2b_api_key)
        except Exception:
            continue


def build_e2b_tools(settings: Settings, sandbox_ids: dict[str, str]) -> list:
    timeout = settings.e2b_execution_timeout_seconds

    @tool
    def run_code(
        code: str,
        runtime: ToolRuntime,
        language: str = "python",
    ) -> str:
        """Run code in this thread's E2B sandbox.

        Python variables and files persist for the thread. `language` is `python` or `javascript`.
        """
        if language not in _ALLOWED_LANGUAGES:
            allowed = ", ".join(sorted(_ALLOWED_LANGUAGES))
            return f"Unsupported language {language!r}. Use one of: {allowed}."

        def execute(sandbox: Sandbox) -> Any:
            return sandbox.run_code(code, language=language, timeout=timeout)

        try:
            execution = use_sandbox(settings, sandbox_ids, _thread_id(runtime), execute)
        except TimeoutException:
            return f"Code execution timed out after {timeout} seconds."
        return format_execution(execution)

    @tool
    def run_command(command: str, runtime: ToolRuntime) -> str:
        """Run a shell command in this thread's E2B sandbox. The working directory and files persist for the thread."""

        def execute(sandbox: Sandbox) -> Any:
            return sandbox.commands.run(command, timeout=timeout)

        try:
            result = use_sandbox(settings, sandbox_ids, _thread_id(runtime), execute)
        except CommandExitException as exc:
            return format_command(exc)
        except TimeoutException:
            return f"Command timed out after {timeout} seconds."
        return format_command(result)

    @tool
    def write_file(path: str, content: str, runtime: ToolRuntime) -> str:
        """Write a file in this thread's E2B sandbox. Overwrites an existing file at the same path."""

        def execute(sandbox: Sandbox) -> str:
            sandbox.files.write(path, content)
            return f"Wrote {path} ({len(content)} characters)."

        return use_sandbox(settings, sandbox_ids, _thread_id(runtime), execute)

    @tool
    def read_file(path: str, runtime: ToolRuntime) -> str:
        """Read a text file from this thread's E2B sandbox."""

        def execute(sandbox: Sandbox) -> str:
            content = sandbox.files.read(path)
            if isinstance(content, bytes):
                content = content.decode("utf-8", errors="replace")
            return _clip(str(content))

        return use_sandbox(settings, sandbox_ids, _thread_id(runtime), execute)

    @tool
    def list_files(runtime: ToolRuntime, path: str = "/home/user") -> str:
        """List files and directories in this thread's E2B sandbox."""

        def execute(sandbox: Sandbox) -> str:
            entries = sandbox.files.list(path)
            if not entries:
                return f"{path} is empty."
            lines = []
            for entry in entries:
                kind = entry.type.value if getattr(entry.type, "value", None) else entry.type
                lines.append(f"{kind} {entry.path}")
            return _clip("\n".join(lines))

        return use_sandbox(settings, sandbox_ids, _thread_id(runtime), execute)

    return [run_code, run_command, write_file, read_file, list_files]
