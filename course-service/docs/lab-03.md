# Lab 03: HTTP API

All 16 operations declared in openapi.yaml use the mock adapter. It stores
course, assignment, submission and review fixtures for the life of the app.
No database, external artifact service or message broker is required.

From course-service run uv sync, then uv run pytest. Set JWT_SECRET to a
local-only value for testing protected routes; run uv run uvicorn src.main:app
and open /docs. The tests issue signed local tokens for the admin, professor
and student roles, verify X-Request-ID propagation, validation, and duplicate
idempotency keys. Do not reuse the tests' signing key outside local tests.
Optional ARTIFACT_PROBE_ORIGIN points to a mock HTTP service whose endpoint
is /{submission_id}. ARTIFACT_PROBE_TIMEOUT is in seconds;
ARTIFACT_PROBE_PARALLEL limits in-flight calls. Without a configured origin
the API returns an empty artifact list without making the network call.
To reproduce the latency experiment: uv run pytest -s tests/test_artifact_probe.py.
A sample run for six requests took 0.097 s at concurrency 1 and 0.045 s at
concurrency 2. The test also checks an enforced timeout using MockTransport.
