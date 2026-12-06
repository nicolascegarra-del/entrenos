"""entrenador IA fase 1: modelo para análisis automáticos, resumen de conversación y diario del entrenador

Revision ID: f2a8c4e6b1d9
Revises: d7f1b5c9e3a6
Create Date: 2026-12-07 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "f2a8c4e6b1d9"
down_revision: str | None = "d7f1b5c9e3a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    op.add_column("ai_provider_config", sa.Column("auto_model", S(length=100), nullable=True))
    op.add_column("chat_conversation", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column("chat_conversation", sa.Column("summary_upto_id", sa.Integer(), nullable=True))
    op.create_table(
        "coach_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("kind", S(length=16), nullable=False),
        sa.Column("summary", S(length=200), nullable=False),
        sa.Column(
            "related_session_id",
            sa.Integer(),
            sa.ForeignKey("planned_session.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("outcome", S(length=16), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_coach_log_user_id", "coach_log", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_coach_log_user_id", table_name="coach_log")
    op.drop_table("coach_log")
    op.drop_column("chat_conversation", "summary_upto_id")
    op.drop_column("chat_conversation", "summary")
    op.drop_column("ai_provider_config", "auto_model")
