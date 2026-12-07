"""Otros nombres de los conductores (tabla `host_aliases`). Solo crea la tabla.

Revision ID: 0016
Revises: 0015
"""
from alembic import op
import sqlalchemy as sa

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "host_aliases",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("host_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("key", sa.String(length=150), nullable=False),
        sa.ForeignKeyConstraint(
            ["host_id"], ["hosts.id"], name=op.f("fk_host_aliases_host_id_hosts"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_host_aliases")),
        sa.UniqueConstraint("key", name=op.f("uq_host_aliases_key")),
    )
    op.create_index(op.f("ix_host_aliases_host_id"), "host_aliases", ["host_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_host_aliases_host_id"), table_name="host_aliases")
    op.drop_table("host_aliases")
