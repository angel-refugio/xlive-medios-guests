"""Invitado y su vínculo N↔N con categorías."""
from sqlalchemy import CheckConstraint, Column, ForeignKey, String, Table, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates

from app.db.base import Base
from app.models.catalogs import Borough, GuestCategory
from app.services.catalogs import normalize_name

guest_category_links = Table(
    "guest_category_links",
    Base.metadata,
    Column("guest_id", ForeignKey("guests.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "category_id",
        ForeignKey("guest_categories.id", ondelete="RESTRICT"),
        primary_key=True,
    ),
)


class Guest(Base):
    __tablename__ = "guests"
    __table_args__ = (
        CheckConstraint("approx_age IS NULL OR approx_age >= 0", name="approx_age_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(255))
    # Se llena solo al asignar `full_name` (ver `_sync_normalized_name`): base de la búsqueda sin
    # acentos ni mayúsculas, que funciona igual en PostgreSQL y SQLite.
    normalized_name: Mapped[str] = mapped_column(
        String(255), default="", server_default="", index=True
    )
    organization: Mapped[str | None] = mapped_column(String(255))
    role: Mapped[str | None] = mapped_column(String(255))
    notes: Mapped[str | None] = mapped_column(Text)
    approx_age: Mapped[int | None]
    borough_id: Mapped[int | None] = mapped_column(
        ForeignKey("boroughs.id", ondelete="RESTRICT")
    )

    borough: Mapped[Borough | None] = relationship()
    categories: Mapped[list[GuestCategory]] = relationship(secondary=guest_category_links)
    contacts: Mapped[list["Contact"]] = relationship(  # noqa: F821
        back_populates="guest", cascade="all, delete-orphan", passive_deletes=True
    )
    participations: Mapped[list["Participation"]] = relationship(  # noqa: F821
        back_populates="guest", cascade="all, delete-orphan", passive_deletes=True
    )

    @validates("full_name")
    def _sync_normalized_name(self, _key: str, value: str) -> str:
        self.normalized_name = normalize_name(value)
        return value
