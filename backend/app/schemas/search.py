"""Esquemas de la búsqueda de invitados (Fase 4). Solo salida: nunca incluyen valores de contactos."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class SearchCategory(BaseModel):
    id: int
    name: str


class SearchBorough(BaseModel):
    id: int
    name: str


class SearchParticipation(BaseModel):
    video_id: int
    youtube_video_id: str
    title: str
    published_at: datetime | None
    program: str | None
    # Solo si el video no tiene programa confirmado.
    proposed_program: str | None = None
    video_type: str | None
    event_borough: str | None
    # False = la propone la IA y nadie la ha revisado.
    reviewed: bool


class SearchGuestOut(BaseModel):
    # None = invitado propuesto por la IA que todavía no está registrado.
    id: int | None
    full_name: str
    status: Literal["reviewed", "unreviewed"]
    categories: list[SearchCategory]
    approx_age: int | None
    borough: SearchBorough | None
    # Solo el número y los tipos ("ocultos por seguridad"); los valores nunca salen por aquí.
    contact_count: int
    contact_types: list[str]
    # Re-contacto (Fase 6): última participación revisada y tiempo sin salir; None si no hay fecha
    # (invitado sin revisar o sin participaciones revisadas).
    last_participation_at: datetime | None = None
    months_since_last: int | None = None
    recontact_level: Literal["recent", "amber", "red"] | None = None
    participations: list[SearchParticipation]


class SearchGuestPage(BaseModel):
    items: list[SearchGuestOut]
    total: int
    page: int
    page_size: int


class SearchVideoGuest(BaseModel):
    # None = invitado propuesto por la IA que todavía no está registrado.
    id: int | None
    full_name: str
    status: Literal["reviewed", "unreviewed"]
    # De esta participación: False = la propone la IA y nadie la ha revisado.
    reviewed: bool
    categories: list[str]
    # Solo el número: los valores de los contactos nunca salen por aquí.
    contact_count: int


class SearchVideoOut(BaseModel):
    id: int
    youtube_video_id: str
    title: str
    published_at: datetime | None
    duration_seconds: int | None
    program: str | None
    proposed_program: str | None = None
    video_type: str | None
    event_borough: str | None
    guests: list[SearchVideoGuest]


class SearchHostOption(BaseModel):
    id: int
    name: str
    reviewed_videos: int


class SearchHostVideo(SearchVideoOut):
    # False = el conductor lo propone la ingesta y nadie ha revisado el video.
    host_reviewed: bool


class SearchHostPage(BaseModel):
    items: list[SearchHostVideo]
    total: int
    page: int
    page_size: int


class SearchVideoPage(BaseModel):
    items: list[SearchVideoOut]
    total: int
    page: int
    page_size: int
