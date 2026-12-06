"""quedadas y retos de grupo cooperativos

Revision ID: d7f1b5c9e3a6
Revises: c5e9a3b7d1f4
Create Date: 2026-12-06 18:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d7f1b5c9e3a6"
down_revision: str | None = "c5e9a3b7d1f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = sqlmodel.sql.sqltypes.AutoString


def _fk(column: str, table: str = "user", ondelete: str = "CASCADE", nullable: bool = False) -> sa.Column:
    return sa.Column(column, sa.Integer(), sa.ForeignKey(f"{table}.id", ondelete=ondelete), nullable=nullable)


def _now(column: str) -> sa.Column:
    return sa.Column(column, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False)


def upgrade() -> None:
    op.create_table(
        "meetup",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("organizer_id"),
        sa.Column("title", S(length=120), nullable=False),
        sa.Column("sport", S(length=10), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("meet_lat", sa.Float(), nullable=False),
        sa.Column("meet_lon", sa.Float(), nullable=False),
        sa.Column("place", S(length=120), nullable=False),
        sa.Column("geometry", postgresql.JSONB(), nullable=True),
        sa.Column("distance_m", sa.Float(), nullable=True),
        sa.Column("pace", S(length=40), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=True),
        sa.Column("visibility", S(length=10), nullable=False),
        sa.Column("notes", S(length=500), nullable=False),
        sa.Column("status", S(length=10), nullable=False),
        _now("created_at"),
    )
    op.create_index("ix_meetup_starts_at", "meetup", ["starts_at"])
    op.create_index("ix_meetup_organizer_starts", "meetup", ["organizer_id", "starts_at"])
    op.create_table(
        "meetup_attendee",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("meetup_id", "meetup"),
        _fk("user_id"),
        sa.Column("status", S(length=10), nullable=False),
        _fk("activity_id", "activity", "SET NULL", True),
        _now("updated_at"),
        sa.UniqueConstraint("meetup_id", "user_id"),
    )
    op.create_index("ix_meetup_attendee_user", "meetup_attendee", ["user_id", "status"])
    op.create_table(
        "group_challenge",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("creator_id"),
        sa.Column("name", S(length=80), nullable=False),
        sa.Column("metric", S(length=10), nullable=False),
        sa.Column("sport", S(length=10), nullable=False),
        sa.Column("target", sa.Float(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=False),
        sa.Column("status", S(length=10), nullable=False),
        sa.Column("achieved_at", sa.DateTime(timezone=True), nullable=True),
        _now("created_at"),
    )
    op.create_index("ix_group_challenge_creator_id", "group_challenge", ["creator_id"])
    op.create_table(
        "group_challenge_member",
        sa.Column("id", sa.Integer(), primary_key=True),
        _fk("challenge_id", "group_challenge"),
        _fk("user_id"),
        sa.Column("status", S(length=10), nullable=False),
        _now("updated_at"),
        sa.UniqueConstraint("challenge_id", "user_id"),
    )
    op.create_index("ix_group_challenge_member_user", "group_challenge_member", ["user_id", "status"])


def downgrade() -> None:
    op.drop_table("group_challenge_member")
    op.drop_table("group_challenge")
    op.drop_table("meetup_attendee")
    op.drop_table("meetup")
