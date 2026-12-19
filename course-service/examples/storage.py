"""Compose-only stand-in. Every valid submission ID has a demo file."""

from uuid import UUID

from fastapi import FastAPI

app = FastAPI()


@app.get("/")
def available(submission_id: UUID):
    return {"available": True, "submission_id": submission_id}
