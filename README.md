# TradeCredit AI

A web app that reads a (synthetic) import-finance loan application, extracts its details with an LLM,
scores the borrower with a deterministic scorecard and recommends **Fund, Refer or Decline** with a
credit memo that cites the lending policy. A human reviewer can override every decision.

> Status: the path from upload to decision runs from end to end. Built over a 16-week systems design internship (Oct 2026 to Jan 2027).

## Architecture

FastAPI validates an upload, queues a job and answers 202. A worker runs Parse -> Extract -> Score -> Decide, and
stops for a person when a check fails or the answer is Refer. Everything is kept in memory, or in Postgres when
`TC_DATABASE_URL` is set, the job queue included ([ADR-0002](docs/adr/0002-jobs-in-postgres.md)). The model sits
behind a port and only extracts: plain code checks what it read, scores it and decides.

## Run locally

You need [uv](https://docs.astral.sh/uv/) and Node 24. No API key and no model: the four demo packs come with
the answers a local model (Qwen3-8B) gave, and everything after the model runs for real.

1. In `backend/`: `uv sync`, then `TC_LLM_PROVIDER=saved uv run uvicorn app.main:app`
2. In `frontend/`: `npm ci`, `npm run build`, then `npm start` (`npm run dev` while changing it)
3. Open <http://localhost:3100> and upload the five PDFs of a pack in `data/synthetic/v3/packs/demo/`

For any other pack, set up a model first. `.env.example` lists the settings.

## Docs

- [Design doc](docs/design.md)
- [Domain glossary](docs/domain.md)
- [Architecture decision records](docs/adr/)
