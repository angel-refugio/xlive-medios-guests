"""Pulido: evidencia del talento propuesto por la IA para cada invitado candidato.

Agrega `staging_guest_candidates.category_evidence` (nula para lo ya cargado).

Revision ID: 0014
Revises: 0013
"""
from alembic import op
import sqlalchemy as sa

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("staging_guest_candidates", sa.Column("category_evidence", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("staging_guest_candidates", "category_evidence")
