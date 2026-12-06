"""tramos: tramos con clasificación abierta, pasadas, estrellas, denuncias y consentimiento

Revision ID: b3d7f1a9c2e4
Revises: a1c5e9d3b7f2
Create Date: 2026-12-06 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "b3d7f1a9c2e4"
down_revision: str | None = "a1c5e9d3b7f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = sqlmodel.sql.sqltypes.AutoString
NOW = sa.text("now()")


def _created() -> sa.Column:
    return sa.Column("created_at", sa.DateTime(timezone=True), server_default=NOW, nullable=False)


def upgrade() -> None:
    op.add_column(
        "social_profile", sa.Column("segments_public", sa.Boolean(), server_default=sa.false(), nullable=False)
    )
    op.create_table(
        "segment",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("creator_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="SET NULL"), nullable=True),
        sa.Column("name", S(length=80), nullable=False),
        sa.Column("sport", S(length=10), nullable=False),
        sa.Column("polyline", postgresql.JSONB(), server_default=sa.text("'[]'"), nullable=False),
        sa.Column("distance_m", sa.Float(), nullable=False),
        sa.Column("elev_gain_m", sa.Float(), nullable=False),
        sa.Column("avg_grade", sa.Float(), nullable=False),
        sa.Column("min_lat", sa.Float(), nullable=False),
        sa.Column("max_lat", sa.Float(), nullable=False),
        sa.Column("min_lon", sa.Float(), nullable=False),
        sa.Column("max_lon", sa.Float(), nullable=False),
        sa.Column("source", S(length=8), nullable=False),
        sa.Column("status", S(length=8), nullable=False),
        _created(),
    )
    op.create_index("ix_segment_creator_id", "segment", ["creator_id"])
    op.create_index("ix_segment_bbox", "segment", ["sport", "status", "min_lat", "max_lat", "min_lon", "max_lon"])
    op.create_table(
        "segment_effort",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("segment_id", sa.Integer(), sa.ForeignKey("segment.id", ondelete="CASCADE"), nullable=False),
        sa.Column("activity_id", sa.Integer(), sa.ForeignKey("activity.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("elapsed_s", sa.Float(), nullable=False),
        sa.Column("start_idx", sa.Integer(), nullable=False),
        sa.Column("end_idx", sa.Integer(), nullable=False),
        sa.Column("avg_hr", sa.Float(), nullable=True),
        sa.Column("start_time", sa.DateTime(timezone=True), nullable=False),
        _created(),
        sa.UniqueConstraint("activity_id", "segment_id", "start_idx"),
    )
    op.create_index("ix_segment_effort_activity_id", "segment_effort", ["activity_id"])
    op.create_index("ix_segment_effort_board", "segment_effort", ["segment_id", "elapsed_s"])
    op.create_index("ix_segment_effort_user", "segment_effort", ["user_id", "segment_id"])
    reason = sa.Column("reason", S(length=200), nullable=False)
    for table, extra in (("segment_star", []), ("segment_report", [reason])):
        op.create_table(
            table,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("segment_id", sa.Integer(), sa.ForeignKey("segment.id", ondelete="CASCADE"), nullable=False),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
            *extra,
            _created(),
            sa.UniqueConstraint("segment_id", "user_id"),
        )
        op.create_index(f"ix_{table}_segment_id", table, ["segment_id"])
    op.create_index("ix_segment_star_user_id", "segment_star", ["user_id"])


def downgrade() -> None:
    op.drop_table("segment_report")
    op.drop_table("segment_star")
    op.drop_table("segment_effort")
    op.drop_table("segment")
    op.drop_column("social_profile", "segments_public")
