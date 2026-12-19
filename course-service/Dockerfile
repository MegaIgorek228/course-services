FROM python:3.14-slim AS builder
WORKDIR /app
RUN pip install uv==0.10.11
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

FROM python:3.14-slim
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN useradd --uid 10001 course && mkdir /data && chown course:course /data
COPY --from=builder /app/.venv .venv
COPY . .
USER course
CMD ["uvicorn", "src.main:app", "--host", "0.0.0.0"]
