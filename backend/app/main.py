"""Wires the real pieces together. Run it with: uv run uvicorn app.main:app --reload"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.adapters.memory import (
    InMemoryFileStorage,
    InMemoryJobQueue,
    InMemoryParsedStore,
    InMemoryUnitOfWork,
)
from app.adapters.pymupdf_parser import PyMuPDFParser
from app.api.applications import create_app
from app.domain.application import ApplicationState
from app.services.pipeline import RetryPolicy, parse_step
from app.workers.loop import Worker

uow = InMemoryUnitOfWork()
queue = InMemoryJobQueue()
storage = InMemoryFileStorage()
parsed = InMemoryParsedStore()
steps = {ApplicationState.PARSING: parse_step(storage, PyMuPDFParser(), parsed)}


@asynccontextmanager
async def lifespan(api: FastAPI) -> AsyncIterator[None]:
    # shortcut: the worker is a thread inside the API process because every store lives in this
    # process's memory; give it its own process (Celery) once the stores move to Postgres and Redis.
    worker = Worker(queue, uow, steps, RetryPolicy())
    worker.start()
    yield
    worker.stop()
    worker.join(timeout=5)


app = create_app(uow, queue, lifespan)
