"""Persistence models. IDs and UTC instants use portable UUID/ISO text."""

from __future__ import annotations

from sqlalchemy import JSON, ForeignKey, Text, UniqueConstraint
from sqlalchemy.ext.asyncio import AsyncAttrs
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(AsyncAttrs, DeclarativeBase):
    pass


class Entity(Base):
    __abstract__ = True
    id: Mapped[str] = mapped_column(primary_key=True)


class Course(Entity):
    __tablename__ = "courses"
    title: Mapped[str]
    description: Mapped[str | None] = mapped_column(Text)
    teacher_id: Mapped[str]
    status: Mapped[str]
    created_at: Mapped[str]
    updated_at: Mapped[str]
    assignments: Mapped[list[Assignment]] = relationship(
        lazy="raise", passive_deletes="all"
    )


class Assignment(Entity):
    __tablename__ = "assignments"
    title: Mapped[str]
    description: Mapped[str | None] = mapped_column(Text)
    course_id: Mapped[str] = mapped_column(
        ForeignKey("courses.id", ondelete="CASCADE"), index=True
    )
    attempts_limit: Mapped[int]
    date_start: Mapped[str]
    date_end: Mapped[str]
    materials_url: Mapped[str | None]
    created_at: Mapped[str]
    updated_at: Mapped[str]


class Submission(Entity):
    __tablename__ = "submissions"
    assignment_id: Mapped[str] = mapped_column(
        ForeignKey("assignments.id", ondelete="CASCADE"), index=True
    )
    student_id: Mapped[str]
    repository_url: Mapped[str]
    submitted_at: Mapped[str]
    status: Mapped[str]
    artifacts_url: Mapped[str | None]
    review: Mapped[Review | None] = relationship(lazy="selectin", passive_deletes="all")

    @property
    def review_id(self):
        return self.review.id if self.review else None


class Review(Entity):
    __tablename__ = "reviews"
    submission_id: Mapped[str] = mapped_column(
        ForeignKey("submissions.id", ondelete="CASCADE"), unique=True
    )
    type: Mapped[str]
    feedback: Mapped[str | None]
    mark: Mapped[float]
    status: Mapped[str]
    created_at: Mapped[str]


class Outbox(Entity):
    __tablename__ = "outbox"
    event: Mapped[str]
    aggregate_id: Mapped[str]
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[str]
    published_at: Mapped[str | None]


class Receipt(Entity):
    __tablename__ = "receipts"
    __table_args__ = (UniqueConstraint("scope", "key"),)
    scope: Mapped[str]
    key: Mapped[str]
    fingerprint: Mapped[str]
    response: Mapped[dict] = mapped_column(JSON)
