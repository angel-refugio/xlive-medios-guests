"""Conductores de cada video (tabla `video_hosts`).

Solo crea la tabla; no toca datos. Los videos ya revisados se rellenan con
`python -m scripts.backfill_video_hosts`.

Revision ID: 0015
Revises: 0014
"""
from alembic import op
import sqlalchemy as sa

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "video_hosts",
        sa.Column("video_id", sa.Integer(), nullable=False),
        sa.Column("host_id", sa.Integer(), nullable=False),
        sa.Column("extracted_name", sa.String(length=150), nullable=True),
        sa.ForeignKeyConstraint(
            ["video_id"], ["videos.id"], name=op.f("fk_video_hosts_video_id_videos"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["host_id"], ["hosts.id"], name=op.f("fk_video_hosts_host_id_hosts"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("video_id", "host_id", name=op.f("pk_video_hosts")),
    )
    op.create_index(op.f("ix_video_hosts_host_id"), "video_hosts", ["host_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_video_hosts_host_id"), table_name="video_hosts")
    op.drop_table("video_hosts")
