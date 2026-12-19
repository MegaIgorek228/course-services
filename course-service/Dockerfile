FROM python:3.14-slim AS builder
WORKDIR /app
RUN pip install --no-cache-dir uv==0.10.11
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project

FROM python:3.14-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --uid 10001 --no-create-home course && mkdir /data && chown course:course /data
COPY --from=builder /app/.venv .venv
COPY src/ src/
COPY migrations/ migrations/
COPY examples/storage.py examples/storage.py
COPY alembic.ini log-config.yaml ./
USER course
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
