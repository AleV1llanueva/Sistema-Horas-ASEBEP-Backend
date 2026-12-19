"""permitir num_referencia nula en aportaciones

Revision ID: d1e2f3a4b5c6
Revises: c8d9e0f1a2b3
Create Date: 2026-12-19 00:00:00.000000

El número de referencia pasa a ser opcional en el formulario de envío.
Cuando el estudiante lo deja vacío se guarda NULL en lugar de un string
vacío. La restricción UNIQUE se conserva: múltiples NULL no colisionan.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "d1e2f3a4b5c6"
down_revision: Union[str, Sequence[str], None] = "c8d9e0f1a2b3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column(
        "aportaciones",
        "num_referencia",
        existing_type=sa.String(),
        nullable=True,
    )


def downgrade() -> None:
    # Las filas sin referencia no pueden volver a NOT NULL sin un valor.
    op.execute(
        "UPDATE aportaciones SET num_referencia = 'SIN-REF-' || id "
        "WHERE num_referencia IS NULL"
    )
    op.alter_column(
        "aportaciones",
        "num_referencia",
        existing_type=sa.String(),
        nullable=False,
    )
