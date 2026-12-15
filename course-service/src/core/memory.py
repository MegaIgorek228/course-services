"""In-memory adapter for the unit-of-work port."""
from asyncio import Lock
from contextlib import asynccontextmanager
from copy import deepcopy
from types import SimpleNamespace


class Row(SimpleNamespace):
    @property
    def review_id(self):
        return self.review.id if self.review else None


class MemoryRepository:
    def __init__(self, tables):
        self.tables = tables

    async def get(self, kind, id):
        if kind == "review":
            return next((r for r in self.tables[kind].values()
                         if r.submission_id == str(id)), None)
        return self.tables[kind].get(str(id))

    async def page(self, kind, offset, limit):
        rows = list(self.tables[kind].values())
        return rows[offset:offset+limit], len(rows)

    async def count_attempts(self, assignment, student):
        return sum(r.assignment_id == assignment and r.student_id == student
                   for r in self.tables["submission"].values())

    async def receipt(self, scope, key):
        return next((r for r in self.tables["receipt"].values()
                     if r.scope == scope and r.key == key), None)

    async def save(self, kind, **values):
        if kind == "submission":
            values.setdefault("artifacts_url", None)
        row = Row(kind=kind, **values)
        self.tables[kind][row.id] = row
        if kind == "review":
            self.tables["submission"][row.submission_id].review = row
        return row

    async def delete(self, obj):
        children = {"course": ("assignment", "course_id"),
                    "assignment": ("submission", "assignment_id"),
                    "submission": ("review", "submission_id")}
        if obj.kind in children:
            child, field = children[obj.kind]
            for row in list(self.tables[child].values()):
                if getattr(row, field) == obj.id:
                    await self.delete(row)
        if obj.kind == "review" and obj.submission_id in self.tables["submission"]:
            self.tables["submission"][obj.submission_id].review = None
        del self.tables[obj.kind][obj.id]


class MemoryStore:
    def __init__(self):
        self.tables = {k: {} for k in ("course", "assignment", "submission",
                                      "review", "outbox", "receipt")}
        self.lock = Lock()

    @asynccontextmanager
    async def transaction(self):
        async with self.lock:
            working = deepcopy(self.tables)
            yield SimpleNamespace(repo=MemoryRepository(working))
            self.tables = working
