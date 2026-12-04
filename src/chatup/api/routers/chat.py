from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from chatup.api.deps import AppRuntimeDep, PoolDep, UserIdDep
from chatup.repositories import touch_thread
from chatup.schemas.api import (
    ChatRequest,
    ChatResponse,
    CompactThreadResult,
    CompactionSummaryResponse,
    MessageResponse,
)
from chatup.services.chat import (
    chat_once,
    chat_stream,
    compact_thread_history,
    get_thread_compaction,
    get_thread_messages,
)

router = APIRouter(prefix="/api/threads", tags=["chat"])


@router.get("/{thread_id}/messages", response_model=MessageResponse)
def list_thread_messages(
    thread_id: str,
    pool: PoolDep,
    runtime: AppRuntimeDep,
    user_id: UserIdDep,
) -> MessageResponse:
    messages = get_thread_messages(pool, runtime, user_id, thread_id)
    return MessageResponse(thread_id=thread_id, messages=messages)


@router.get("/{thread_id}/compaction", response_model=CompactionSummaryResponse)
def get_thread_compaction_summary(
    thread_id: str,
    pool: PoolDep,
    runtime: AppRuntimeDep,
    user_id: UserIdDep,
) -> CompactionSummaryResponse:
    return CompactionSummaryResponse(
        **get_thread_compaction(pool, runtime, user_id, thread_id)
    )


@router.post("/{thread_id}/compact", response_model=CompactThreadResult)
def compact_thread(
    thread_id: str,
    pool: PoolDep,
    runtime: AppRuntimeDep,
    user_id: UserIdDep,
) -> CompactThreadResult:
    try:
        result = compact_thread_history(pool, runtime, user_id, thread_id)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return CompactThreadResult(**result)


@router.post("/{thread_id}/chat", response_model=ChatResponse)
def chat_in_thread(
    thread_id: str,
    body: ChatRequest,
    pool: PoolDep,
    runtime: AppRuntimeDep,
    user_id: UserIdDep,
) -> ChatResponse:
    try:
        reply, tid = chat_once(pool, runtime, user_id, thread_id, body.message)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    touch_thread(pool, thread_id)
    return ChatResponse(reply=reply, thread_id=tid)


@router.post("/{thread_id}/chat/stream")
def stream_chat_in_thread(
    thread_id: str,
    body: ChatRequest,
    pool: PoolDep,
    runtime: AppRuntimeDep,
    user_id: UserIdDep,
) -> StreamingResponse:
    try:
        events = chat_stream(pool, runtime, user_id, thread_id, body.message)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )