from __future__ import annotations

from fastapi import APIRouter

from chatup.api.deps import AppRuntimeDep, UserIdDep
from chatup.schemas.api import MemoryByTypeResponse, MemoryListReponse, MemoryType
from chatup.services.memory import list_all_memory, list_memory_by_type

router = APIRouter(prefix="/api/memory", tags=["memory"])


@router.get("/", response_model=MemoryListReponse)
def list_memory(
    user_id: UserIdDep,
    runtime: AppRuntimeDep,
) -> MemoryListReponse:
    data = list_all_memory(runtime, user_id)
    return MemoryListReponse(**data)


@router.get("/{memory_type}", response_model=MemoryByTypeResponse)
def list_memory_by_type_api(
    memory_type: MemoryType,
    user_id: UserIdDep,
    runtime: AppRuntimeDep,
) -> MemoryByTypeResponse:
    items = list_memory_by_type(runtime, user_id, memory_type)
    return MemoryByTypeResponse(memory_type=memory_type, items=items)

