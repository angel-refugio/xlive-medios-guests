"""Esquemas de la exportación (Fase 5). La contraseña solo viaja en el cuerpo de la petición."""
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class ExportFilters(BaseModel):
    """Los mismos filtros que la pantalla Buscar (`/search/guests` y `/search/videos`)."""

    scope: Literal["reviewed", "unreviewed", "both"] = "reviewed"
    q: str | None = Field(default=None, max_length=200)
    category_ids: list[int] | None = None
    program_ids: list[int] | None = None
    has_contacts: bool | None = None
    contact_type_ids: list[int] | None = None
    published_from: date | None = None
    published_to: date | None = None
    # Re-contacto (Fase 6): solo aplica a la vista por invitado.
    not_seen_months: int | None = Field(default=None, ge=1, le=600)
    # Fichas por completar (solo vista por invitado): les falta al menos uno de estos datos.
    missing: list[Literal["category", "age", "borough", "contact"]] | None = None
    # Solo vista por conductor (obligatorio en ella).
    host_id: int | None = None


class ExportRequest(BaseModel):
    view: Literal["guests", "videos", "hosts"]
    format: Literal["csv", "pdf"]
    # Contraseña del administrador con la sesión iniciada; se pide en cada exportación.
    password: str = Field(min_length=1, max_length=200, repr=False)
    filters: ExportFilters = Field(default_factory=ExportFilters)
