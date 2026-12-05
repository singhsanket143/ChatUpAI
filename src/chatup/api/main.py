from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from chatup.api.deps import shutdown_runtime
from chatup.api.routers import auth, chat, health, memory, threads
from chatup.config import get_settings


@asynccontextmanager
async def _lifespan(application: FastAPI):
    yield
    shutdown_runtime()


def create_app() -> FastAPI:
    get_settings()
    application = FastAPI(title="ChatUp API", version="0.1.0", lifespan=_lifespan)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(health.router)
    application.include_router(auth.router)
    application.include_router(threads.router)
    application.include_router(chat.router)
    application.include_router(memory.router)
    return application


app = create_app()


def run() -> None:
    import uvicorn

    uvicorn.run("chatup.api.main:app", host="0.0.0.0", port=3000, reload=False)
