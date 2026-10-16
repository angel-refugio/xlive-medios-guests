"""Fase 4, paso 1: nombre normalizado del invitado para la búsqueda sin acentos ni mayúsculas.

Agrega `guests.normalized_name` y la rellena para los invitados que ya existen.

Revision ID: 0011
Revises: 0010
"""
import unicodedata

from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _normalize(name: str) -> str:
    """Copia de `app.services.catalogs.normalize_name` (una migración no importa código de la
    app: debe seguir funcionando aunque ese código cambie)."""
    decomposed = unicodedata.normalize("NFD", name)
    without_accents = "".join(c for c in decomposed if not unicodedata.combining(c))
    return " ".join(without_accents.casefold().split())


def upgrade() -> None:
    op.add_column(
        "guests",
        sa.Column("normalized_name", sa.String(255), server_default="", nullable=False),
    )
    connection = op.get_bind()
    guests = sa.table(
        "guests", sa.column("id", sa.Integer), sa.column("full_name", sa.String),
        sa.column("normalized_name", sa.String),
    )
    for guest_id, full_name in connection.execute(sa.select(guests.c.id, guests.c.full_name)).all():
        connection.execute(
            guests.update().where(guests.c.id == guest_id).values(normalized_name=_normalize(full_name))
        )


def downgrade() -> None:
    op.drop_column("guests", "normalized_name")
