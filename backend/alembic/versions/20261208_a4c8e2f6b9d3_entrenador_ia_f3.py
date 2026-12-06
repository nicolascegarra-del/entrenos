"""entrenador IA fase 3: propuestas de crear y borrar sesiones en lote y sesiones del entrenador

Revision ID: a4c8e2f6b9d3
Revises: f2a8c4e6b1d9
Create Date: 2026-12-08 10:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

revision: str = "a4c8e2f6b9d3"
down_revision: str | None = "f2a8c4e6b1d9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = sqlmodel.sql.sqltypes.AutoString
FK = "plan_proposal_planned_session_id_fkey"


def upgrade() -> None:
    # Una propuesta de crear aún no tiene sesión, y al aceptar un borrado la propuesta debe sobrevivir.
    op.alter_column("plan_proposal", "planned_session_id", existing_type=sa.Integer(), nullable=True)
    op.drop_constraint(FK, "plan_proposal", type_="foreignkey")
    op.create_foreign_key(FK, "plan_proposal", "planned_session", ["planned_session_id"], ["id"], ondelete="SET NULL")
    op.add_column("plan_proposal", sa.Column("action", S(length=8), server_default="update", nullable=False))
    op.add_column("plan_proposal", sa.Column("batch_id", S(length=16), nullable=True))
    op.create_index("ix_plan_proposal_batch_id", "plan_proposal", ["batch_id"])
    op.add_column("planned_session", sa.Column("source", S(length=16), server_default="", nullable=False))
    op.add_column("planned_session", sa.Column("template_key", S(length=48), nullable=True))


def downgrade() -> None:
    op.drop_column("planned_session", "template_key")
    op.drop_column("planned_session", "source")
    op.drop_index("ix_plan_proposal_batch_id", table_name="plan_proposal")
    op.drop_column("plan_proposal", "batch_id")
    op.drop_column("plan_proposal", "action")
    op.execute("DELETE FROM plan_proposal WHERE planned_session_id IS NULL")
    op.drop_constraint(FK, "plan_proposal", type_="foreignkey")
    op.create_foreign_key(FK, "plan_proposal", "planned_session", ["planned_session_id"], ["id"], ondelete="CASCADE")
    op.alter_column("plan_proposal", "planned_session_id", existing_type=sa.Integer(), nullable=False)
