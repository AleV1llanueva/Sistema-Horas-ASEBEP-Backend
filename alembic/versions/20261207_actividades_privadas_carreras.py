"""actividades privadas y filtradas por carrera

Revision ID: b7f1c2d3e4a5
Revises: f3c1d2a7b9e4
Create Date: 2026-12-07 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "b7f1c2d3e4a5"
down_revision: Union[str, Sequence[str], None] = "f3c1d2a7b9e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "actividades",
        sa.Column(
            "es_privada",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )
    op.add_column(
        "actividades",
        sa.Column("llave_acceso_hash", sa.String(), nullable=True),
    )
    op.add_column(
        "actividades",
        sa.Column("token_acceso", sa.String(), nullable=True),
    )

    op.create_index(
        "ix_actividades_token_acceso",
        "actividades",
        ["token_acceso"],
        unique=True,
    )
    op.create_index(
        "ix_actividades_llave_acceso_hash",
        "actividades",
        ["llave_acceso_hash"],
        unique=True,
    )

    op.create_table(
        "actividades_carreras",
        sa.Column("actividad_id", sa.Integer(), nullable=False),
        sa.Column("carrera_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ["actividad_id"],
            ["actividades.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["carrera_id"],
            ["carreras.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("actividad_id", "carrera_id"),
    )


def downgrade() -> None:
    op.drop_table("actividades_carreras")
    op.drop_index("ix_actividades_llave_acceso_hash", table_name="actividades")
    op.drop_index("ix_actividades_token_acceso", table_name="actividades")
    op.drop_column("actividades", "token_acceso")
    op.drop_column("actividades", "llave_acceso_hash")
    op.drop_column("actividades", "es_privada")
