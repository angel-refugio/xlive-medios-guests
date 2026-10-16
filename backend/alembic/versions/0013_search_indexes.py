"""Fase 4, paso 6: índices para que el buscador siga rápido con miles de videos.

Sin estos índices, las subconsultas del buscador (participaciones y candidatos de un video,
copias de duplicados, contactos de un invitado, nombre normalizado) recorren las tablas completas:
con datos de prueba (3,500 videos, 1,500 invitados, 6,000 candidatos) pasaron de varios segundos
a menos de 0.1 s al agregarlos.

Revision ID: 0013
Revises: 0012
"""
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

# (nombre del índice, tabla, columna): el nombre sigue la convención ix_<tabla>_<columna> de los modelos.
INDEXES = [
    ("ix_guests_normalized_name", "guests", "normalized_name"),
    ("ix_participations_video_id", "participations", "video_id"),
    ("ix_videos_possible_duplicate_of_video_id", "videos", "possible_duplicate_of_video_id"),
    ("ix_contacts_guest_id", "contacts", "guest_id"),
    ("ix_staging_guest_candidates_video_id", "staging_guest_candidates", "video_id"),
    ("ix_staging_guest_candidates_normalized_name", "staging_guest_candidates", "normalized_name"),
]


def upgrade() -> None:
    for name, table, column in INDEXES:
        op.create_index(name, table, [column])


def downgrade() -> None:
    for name, table, _column in reversed(INDEXES):
        op.drop_index(name, table_name=table)
