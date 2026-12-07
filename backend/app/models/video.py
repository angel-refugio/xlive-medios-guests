"""Video de YouTube. Los metadatos crudos viven aquí, separados de los invitados."""
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.catalogs import Borough, Host, Program, VideoType


class VideoHost(Base):
    """Conductor que aparece en un video, confirmado por una persona (revisión o edición).

    Es distinto de `program_host_links` (conductores habituales del programa).
    """

    __tablename__ = "video_hosts"

    video_id: Mapped[int] = mapped_column(
        ForeignKey("videos.id", ondelete="CASCADE"), primary_key=True
    )
    host_id: Mapped[int] = mapped_column(
        ForeignKey("hosts.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
    # Nombre como venía al revisarlo; permite deshacer una unión de nombres. Null = desde la edición.
    extracted_name: Mapped[str | None] = mapped_column(String(150))

    host: Mapped[Host] = relationship()


class Video(Base):
    __tablename__ = "videos"
    __table_args__ = (
        CheckConstraint(
            "part_of_video_id IS NULL OR part_of_video_id <> id", name="not_part_of_itself"
        ),
        CheckConstraint(
            "guest_status IN ('pending', 'has_guests', 'no_guests')", name="guest_status_valid"
        ),
        CheckConstraint("source IN ('manual', 'youtube')", name="source_valid"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    youtube_video_id: Mapped[str] = mapped_column(String(32), unique=True)
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    playlist: Mapped[str | None] = mapped_column(String(255))
    channel_id: Mapped[str | None] = mapped_column(String(64))
    channel_title: Mapped[str | None] = mapped_column(String(255))
    thumbnail_url: Mapped[str | None] = mapped_column(String(500))
    duration_seconds: Mapped[int | None]

    video_type_id: Mapped[int | None] = mapped_column(
        ForeignKey("video_types.id", ondelete="RESTRICT")
    )
    event_borough_id: Mapped[int | None] = mapped_column(
        ForeignKey("boroughs.id", ondelete="RESTRICT")
    )
    program_id: Mapped[int | None] = mapped_column(
        ForeignKey("programs.id", ondelete="RESTRICT")
    )
    # Si se borra el video original, sus "partes" quedan como videos independientes.
    part_of_video_id: Mapped[int | None] = mapped_column(
        ForeignKey("videos.id", ondelete="SET NULL")
    )
    # Señalado por la ingesta como "posible duplicado" (título+descripción parecidos y
    # published_at cercano); nunca se fusiona ni descarta solo, un humano lo confirma o
    # limpia el campo desde la app.
    possible_duplicate_of_video_id: Mapped[int | None] = mapped_column(
        ForeignKey("videos.id", ondelete="SET NULL"), index=True
    )
    # Cuándo lo procesó por última vez el orquestador (reglas + LLM); null = todavía no.
    # Permite que una corrida omita lo ya procesado sin duplicar candidatos (idempotencia).
    last_ingested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    guest_status: Mapped[str] = mapped_column(
        String(20), server_default="pending", default="pending"
    )

    # 'manual' = cargado a mano desde la app (p. ej. de prueba); 'youtube' = lo trae la ingesta.
    # Permite listar y borrar los manuales cuando lleguen los videos reales.
    source: Mapped[str] = mapped_column(String(20), server_default="manual", default="manual")

    video_type: Mapped[VideoType | None] = relationship()
    program: Mapped[Program | None] = relationship()
    event_borough: Mapped[Borough | None] = relationship()
    participations: Mapped[list["Participation"]] = relationship(  # noqa: F821
        back_populates="video", cascade="all, delete-orphan", passive_deletes=True
    )
    host_links: Mapped[list[VideoHost]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def hosts(self) -> list[Host]:
        return sorted((link.host for link in self.host_links), key=lambda h: h.name.casefold())
