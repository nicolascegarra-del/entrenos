"""retos de ruta: «bate mi tiempo» en un recorrido entre amigos

Revision ID: c5e9a3b7d1f4
Revises: b3d7f1a9c2e4
Create Date: 2026-12-06 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c5e9a3b7d1f4"
down_revision: str | None = "b3d7f1a9c2e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = sqlmodel.sql.sqltypes.AutoString


def _user(column: str, ondelete: str = "CASCADE", nullable: bool = False) -> sa.Column:
    return sa.Column(column, sa.Integer(), sa.ForeignKey("user.id", ondelete=ondelete), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "route_challenge",
        sa.Column("id", sa.Integer(), primary_key=True),
        _user("challenger_id"),
        _user("opponent_id"),
        sa.Column("source", S(length=10), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("name", S(length=120), nullable=False),
        sa.Column("sport", S(length=10), nullable=False),
        sa.Column("geometry", postgresql.JSONB(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("mode", S(length=10), nullable=False),
        sa.Column("target_s", sa.Float(), nullable=True),
        sa.Column("deadline", sa.Date(), nullable=False),
        sa.Column("status", S(length=10), nullable=False),
        _user("winner_id", "SET NULL", True),
        sa.Column("challenger_best_s", sa.Float(), nullable=True),
        sa.Column("challenger_ref", postgresql.JSONB(), nullable=True),
        sa.Column("opponent_best_s", sa.Float(), nullable=True),
        sa.Column("opponent_ref", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_route_challenge_challenger_status", "route_challenge", ["challenger_id", "status"])
    op.create_index("ix_route_challenge_opponent_status", "route_challenge", ["opponent_id", "status"])


def downgrade() -> None:
    op.drop_table("route_challenge")
