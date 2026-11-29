from chatup.agents.runtime import AppRuntime


def list_all_memory(runtime: AppRuntime, user_id: str) -> dict[str, list[dict]]:
    return runtime.list_memories(user_id)


def list_memory_by_type(runtime: AppRuntime, user_id: str, memory_type: str) -> list[dict]:
    return runtime.list_memories_by_type(user_id, memory_type)