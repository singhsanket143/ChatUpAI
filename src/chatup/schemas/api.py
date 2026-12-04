from pydantic import BaseModel, Field 
from typing import Literal


class LoginRequest(BaseModel):
    user_id: str = Field(..., description="The user ID")
    display_name: str = Field(..., description="The display name")


class UserResponse(BaseModel):
    user_id: str = Field(..., description="The user ID")
    display_name: str = Field(..., description="The display name")


class ThreadCreate(BaseModel):
    title: str = Field("New Thread", description="The title of the thread")

class ThreadUpdate(BaseModel):
    title: str = Field(..., description="The title of the thread")

class ThreadResponse(BaseModel):
    thread_id: str = Field(..., description="The thread ID")
    title: str = Field(..., description="The title of the thread")
    created_at: str | None = Field(None, description="The creation timestamp")
    updated_at: str | None = Field(None, description="The last update timestamp")


class MessageItem(BaseModel):
    role: Literal["user", "assistant"] = Field(..., description="The role of the message")
    content: str = Field(..., description="The content of the message")


class MessageResponse(BaseModel):
    thread_id: str = Field(..., description="The thread ID")
    messages: list[MessageItem]


class ChatRequest(BaseModel):
    message: str = Field(..., description="The message to send")

class ChatResponse(BaseModel):
    reply: str = Field(..., description="The reply to the message")
    thread_id: str = Field(..., description="The thread ID")


class CompactionSummaryResponse(BaseModel):
    thread_id: str = Field(..., description="The thread ID")
    has_compaction: bool = Field(..., description="Whether a compaction summary exists")
    summary: str | None = Field(None, description="The latest auto-compaction summary")


class CompactThreadResult(BaseModel):
    thread_id: str = Field(..., description="The thread ID")
    compacted: bool = Field(..., description="Whether history was compacted")
    trigger: str = Field(..., description="What triggered compaction")
    messages_before: int = Field(..., description="Checkpoint message count before compaction")
    messages_after: int = Field(..., description="Checkpoint message count after compaction")
    summary_preview: str = Field("", description="Short preview of the compaction summary")
    summary: str = Field("", description="Full compaction summary")
    detail: str = Field("", description="Human-readable status when nothing was compacted")

MemoryType = Literal["semantic", "episodes", "profile", "procedural"]


class MemoryListReponse(BaseModel):
    semantic: list[dict] = Field(..., description="The semantic memory")
    episodes: list[dict] = Field(..., description="The episodes memory")
    profile: list[dict] = Field(..., description="The profile memory")
    procedural: list[dict] = Field(..., description="The procedural memory")


class MemoryByTypeResponse(BaseModel):
    memory_type: MemoryType = Field(..., description="The memory bucket queried")
    items: list[dict] = Field(..., description="Store items for this memory type")

