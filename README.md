# Course Service — lab 04

The HTTP API invokes application use cases via repository and unit-of-work
interfaces. The local adapter keeps state and outbox events in memory and
commits or rolls back both together. See
[ADR-0001](course-service/docs/adr-0001.md) for the architecture and alternatives.

Run commands from `course-service`:

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked uvicorn src.main:app
```

Set `JWT_SECRET` and `WEBHOOK_SECRET` in your local environment for authenticated
requests. The optional HTTP artifact probe has an explicit timeout and
concurrency limit (see `course-service/.env.example`). With no origin, the
probe performs no network calls. Data is reset when the service restarts.
