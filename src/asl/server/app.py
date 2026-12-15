"""FastAPI application factory for the ASL backend server."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from asl.events import ExperimentStore
from asl.server.manager import ExperimentManager
from asl.server.routes import create_router


def create_app(
    *,
    db_path: Path | str = "results/asl_experiments.db",
    export_dir: Path | str = "results/exports",
    prompts_dir: Path | str | None = None,
) -> FastAPI:
    """Create configured FastAPI application for HTTP and WebSocket control."""
    store = ExperimentStore(db_path)
    resolved_prompts = Path(prompts_dir) if prompts_dir is not None else None
    manager = ExperimentManager(store, prompts_dir=resolved_prompts)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await manager.shutdown()

    app = FastAPI(
        title="Arachne Spacecraft Laboratory API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(create_router(manager, export_dir=Path(export_dir)))
    app.state.experiment_manager = manager
    return app
