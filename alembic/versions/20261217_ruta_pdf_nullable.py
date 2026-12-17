"""permitir ruta_pdf nula tras aprobar aportaciones

Revision ID: c8d9e0f1a2b3
Revises: b7f1c2d3e4a5
Create Date: 2026-12-17 00:00:00.000000

Al aprobar una aportación se elimina su comprobante del disco y se limpian
las rutas. `ruta_pdf` era obligatoria, por eso pasa a ser nullable.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "c8d9e0f1a2b3"
down_revision: Union[str, Sequence[str], None] = "b7f1c2d3e4a5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "aportaciones",
        "ruta_pdf",
        existing_type=sa.String(),
        nullable=True,
    )


def downgrade() -> None:
    # Las filas aprobadas con ruta limpia no pueden volver a NOT NULL.
    op.execute(
        "UPDATE aportaciones SET ruta_pdf = '' WHERE ruta_pdf IS NULL"
    )
    op.alter_column(
        "aportaciones",
        "ruta_pdf",
        existing_type=sa.String(),
        nullable=False,
    )
