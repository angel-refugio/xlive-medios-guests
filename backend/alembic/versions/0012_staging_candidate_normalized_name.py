"""Fase 4, paso 2: nombre normalizado del invitado candidato, para buscar y agrupar los no revisados.

Agrega `staging_guest_candidates.normalized_name` y la rellena para los candidatos existentes.

Revision ID: 0012
Revises: 0011
"""
import unicodedata

from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"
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
        "staging_guest_candidates",
        sa.Column("normalized_name", sa.String(255), server_default="", nullable=False),
    )
    connection = op.get_bind()
    candidates = sa.table(
        "staging_guest_candidates", sa.column("id", sa.Integer),
        sa.column("extracted_name", sa.String), sa.column("normalized_name", sa.String),
    )
    rows = connection.execute(sa.select(candidates.c.id, candidates.c.extracted_name)).all()
    for candidate_id, extracted_name in rows:
        connection.execute(
            candidates.update().where(candidates.c.id == candidate_id)
            .values(normalized_name=_normalize(extracted_name))
        )


def downgrade() -> None:
    op.drop_column("staging_guest_candidates", "normalized_name")
