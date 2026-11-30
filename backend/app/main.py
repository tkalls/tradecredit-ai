"""Wires the real pieces together. Run it with: uv run uvicorn app.main:app --reload"""

from app.adapters.memory import InMemoryJobQueue, InMemoryUnitOfWork
from app.api.applications import create_app

app = create_app(InMemoryUnitOfWork(), InMemoryJobQueue())
