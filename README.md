# TradeCredit AI

A web app that reads a (synthetic) import-finance loan application, extracts its details with an LLM,
scores the borrower with a deterministic scorecard and recommends **Fund, Refer or Decline** with a
credit memo that cites the lending policy. A human reviewer can override every decision.

> Status: Week 0, scaffolding. Built over a 16-week systems design internship (Oct 2026 to Jan 2027).

## Architecture

FastAPI validates an upload, queues a job and answers 202. A worker runs Parse -> Extract -> Score -> Decide, and
stops for a person when a check fails or the answer is Refer. Everything is kept in memory, or in Postgres when
`TC_DATABASE_URL` is set, the job queue included ([ADR-0002](docs/adr/0002-jobs-in-postgres.md)). The model sits
behind a port and only extracts: plain code checks what it read, scores it and decides.

## Run locally

From `backend/`: `uv sync`, then `uv run uvicorn app.main:app`. `.env.example` lists the settings.

## Docs

- [Design doc](docs/design.md)
- [Domain glossary](docs/domain.md)
- [Architecture decision records](docs/adr/)
