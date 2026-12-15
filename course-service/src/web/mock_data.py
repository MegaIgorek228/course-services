"""In-memory fixture adapter for the HTTP contract; no persistent I/O."""

from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4


class Problem(Exception):  # noqa: N818
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def view(kind, row):
    return vars(row)


class MockCourses:
    def __init__(self):
        self.rows = {
            kind: {} for kind in ("course", "assignment", "submission", "review")
        }
        self.receipts = {}

    async def require(self, kind, id):
        row = self.rows[kind].get(id)
        if row is None:
            raise Problem(404, f"{kind.capitalize()} not found")
        return row

    async def page(self, kind, offset, limit):
        rows = list(self.rows[kind].values())
        return {
            "data": [vars(x) for x in rows[offset : offset + limit]],
            "pagination": {"offset": offset, "limit": limit, "total": len(rows)},
        }

    async def create(self, kind, body, actor, key=None, parent=None):
        data = body.model_dump(mode="json")
        slot = (kind, actor, key)
        if key and slot in self.receipts:
            original, row = self.receipts[slot]
            if original != data:
                raise Problem(409, "Idempotency key already used")
            return vars(row)
        if kind == "review":
            if parent in self.rows[kind]:
                raise Problem(409, "Review already exists")
            await self.require("submission", parent)
        now = datetime.now(UTC)
        extras = {
            "course": {"status": "DRAFT"},
            "submission": {
                "status": "SUBMITTED",
                "submitted_at": now,
                "artifacts_url": None,
            },
        }
        row = SimpleNamespace(
            id=uuid4(), created_at=now, updated_at=now, **data, **extras.get(kind, {})
        )
        self.rows[kind][parent or row.id] = row
        if key:
            self.receipts[slot] = (data, row)
        return vars(row)

    async def update(self, kind, id, body):
        row = await self.require(kind, id)
        vars(row).update(body.model_dump(mode="json", exclude_unset=True))
        row.updated_at = datetime.now(UTC)
        return vars(row)

    async def delete(self, kind, id):
        await self.require(kind, id)
        del self.rows[kind][id]
