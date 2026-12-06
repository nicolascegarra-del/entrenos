"""último acceso real de cada usuario (login o renovación de sesión)

Revision ID: e9a3c7f1b5d8
Revises: d7f1b5c9e3a6
Create Date: 2026-12-06 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e9a3c7f1b5d8"
down_revision: str | None = "d7f1b5c9e3a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("user", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(op.f("ix_user_last_seen_at"), "user", ["last_seen_at"])
    # Hasta ahora solo se guardaba el último login: es el mejor punto de partida.
    op.execute('UPDATE "user" SET last_seen_at = last_login_at')


def downgrade() -> None:
    op.drop_index(op.f("ix_user_last_seen_at"), table_name="user")
    op.drop_column("user", "last_seen_at")
