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
    participations: list[SearchParticipation]


class SearchGuestPage(BaseModel):
    items: list[SearchGuestOut]
    total: int
    page: int
    page_size: int
