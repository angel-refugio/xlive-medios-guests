"""Fase 3, paso 7: esquemas de Staging Review (candidatos pendientes de revisión humana)."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.guests import _clean_optional_text
from app.schemas.videos import VideoSummary

CandidateStatus = Literal["pending", "accepted", "rejected"]


def _clean_value(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        raise ValueError("El valor no puede estar vacío")
    return value


# --- Invitados candidatos -----------------------------------------------------

class GuestCandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    video: VideoSummary
    extracted_name: str
    found_in_title: bool
    found_in_description: bool
    is_possible_group: bool
    category_match: str | None
    category_is_new_suggestion: bool
    category_evidence: str | None = None
    raw_confidence: float
    adjusted_confidence: float
    evidence: str
    extraction_method: str
    status: CandidateStatus
    linked_guest_id: int | None
    reviewed_at: datetime | None
    created_at: datetime


class GuestCandidatePage(BaseModel):
    items: list[GuestCandidateOut]
    total: int
    page: int
    page_size: int


class GuestCandidateAccept(BaseModel):
    """Vincula a un invitado existente (`existing_guest_id`) o crea uno nuevo.

    Si se omite `full_name` al crear uno nuevo, se usa `extracted_name` del candidato.
    """

    existing_guest_id: int | None = None
    full_name: str | None = None
    organization: str | None = Field(default=None, max_length=255)
    role: str | None = Field(default=None, max_length=255)
    notes: str | None = None
    approx_age: int | None = Field(default=None, ge=0, le=120)
    borough_id: int | None = None
    category_ids: list[int] = []
    new_categories: list[str] = []

    _clean_texts = field_validator("organization", "role", "notes")(_clean_optional_text)
    _clean_full_name = field_validator("full_name")(_clean_optional_text)


class GuestSuggestion(BaseModel):
    """Invitado existente con nombre parecido, para no duplicar (FR-001)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str


# --- Contactos candidatos ------------------------------------------------------

class ContactCandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    video: VideoSummary
    guest_candidate_id: int | None
    type_hint: str
    value: str
    raw_confidence: float
    extraction_method: str
    # Lo que propone la IA; el humano decide al aceptar (el invitado nunca se infiere solo).
    relationship_name: str | None = None
    evidence: str | None = None
    doubtful: bool = False
    doubtful_reason: str | None = None
    guest_name: str | None = None
    possible_guest_name: str | None = None
    status: CandidateStatus
    linked_contact_id: int | None
    reviewed_at: datetime | None
    created_at: datetime


class ContactCandidatePage(BaseModel):
    items: list[ContactCandidateOut]
    total: int
    page: int
    page_size: int


class ContactCandidateAccept(BaseModel):
    """El invitado al que se le atribuye el contacto es explícito: nunca se infiere solo."""

    guest_id: int
    contact_type_id: int
    value: str | None = None
    note: str | None = Field(default=None, max_length=500)
    # Propio / mánager / patrocinador (catálogo `contact_relationships`); opcional.
    relationship_id: int | None = None

    _clean_value = field_validator("value")(_clean_value)
    _clean_note = field_validator("note")(_clean_optional_text)


# --- Revisión por video (Staging Review rediseñado) ----------------------------

ReviewFilter = Literal[
    "pending", "with_guests", "with_contacts", "doubtful_contacts", "no_candidates", "no_guests", "short",
    "reviewed", "duplicates",
]


class ReviewGuestCandidate(BaseModel):
    """Un invitado candidato pendiente, tal como se muestra dentro de la tarjeta del video."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    extracted_name: str
    adjusted_confidence: float
    is_possible_group: bool
    category_match: str | None
    category_is_new_suggestion: bool
    # Frase del texto que sustenta el talento propuesto por la IA (instrucciones v6).
    category_evidence: str | None = None
    found_in_title: bool
    found_in_description: bool
    evidence: str


class ReviewContactCandidate(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    type_hint: str
    value: str
    relationship_name: str | None = None
    evidence: str | None = None
    doubtful: bool = False
    doubtful_reason: str | None = None
    guest_name: str | None = None
    possible_guest_name: str | None = None
    # Candidato de invitado al que la IA lo asignó (puede ya no estar pendiente) y tipo del
    # catálogo que corresponde a la pista, para dejarlos preseleccionados en la tarjeta.
    guest_candidate_id: int | None = None
    suggested_contact_type_id: int | None = None


class ReviewParticipant(BaseModel):
    """Invitado que ya participa en el video (para asignarle contactos que quedaron pendientes)."""

    id: int
    full_name: str


class ReviewDoubtful(BaseModel):
    """Un nombre que la ingesta no pudo clasificar; `guess` es solo la pista del LLM."""

    name: str
    guess: Literal["guest", "host", "unknown"] = "unknown"


class ReviewVideoOut(BaseModel):
    id: int
    youtube_video_id: str
    title: str
    description: str | None
    published_at: datetime | None
    guest_status: str
    possible_duplicate_of_video_id: int | None
    # Solo la copia de un par de duplicados (la que no se conserva); el original no lo es.
    is_duplicate_copy: bool = False
    # Programa ya asignado al video, y lo que propone la ingesta (programa del catálogo y
    # conductores). Los conductores son del programa: `program_host_names` son los que ya tiene.
    program_id: int | None = None
    suggested_program_id: int | None = None
    suggested_host_names: list[str] = []
    program_host_names: list[str] = []
    # Para un clic: nombres dudosos, y conductores habituales de la serie/programa que el texto
    # del video no menciona (sin repetir los ya sugeridos).
    doubtful_names: list[ReviewDoubtful] = []
    usual_host_names: list[str] = []
    guest_candidates: list[ReviewGuestCandidate]
    contact_candidates: list[ReviewContactCandidate]
    participants: list[ReviewParticipant] = []


class ReviewVideoPage(BaseModel):
    items: list[ReviewVideoOut]
    total: int
    page: int
    page_size: int


class ReviewCounts(BaseModel):
    """Cuántos videos hay en cada filtro (los contadores de la barra superior)."""

    pending: int
    with_guests: int
    with_contacts: int
    doubtful_contacts: int
    no_candidates: int
    no_guests: int
    short: int
    reviewed: int
    duplicates: int


class ReviewGuestAccept(BaseModel):
    """Acepta un candidato. `full_name` es el nombre ya corregido por quien revisa; si se omite,
    se usa el extraído. `existing_guest_id` vincula con un invitado que ya existe."""

    candidate_id: int
    full_name: str | None = None
    existing_guest_id: int | None = None
    # Talento que quien revisa asigna al aprobar: uno del catálogo (`category_id`) o uno nuevo
    # (`new_category`, se crea). Se AGREGA a las categorías que el invitado ya tenga; nunca las reemplaza.
    category_id: int | None = None
    new_category: str | None = Field(default=None, max_length=150)

    _clean_full_name = field_validator("full_name")(_clean_optional_text)
    _clean_new_category = field_validator("new_category")(_clean_optional_text)

    @model_validator(mode="after")
    def _one_category(self) -> "ReviewGuestAccept":
        if self.category_id is not None and self.new_category:
            raise ValueError("Elige una categoría del catálogo o una nueva, no las dos")
        return self


class ReviewAddedGuest(BaseModel):
    """Invitado que quien revisa agrega a mano (la extracción no lo encontró)."""

    full_name: str
    existing_guest_id: int | None = None

    @field_validator("full_name")
    @classmethod
    def _required_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("El nombre no puede estar vacío")
        return value


class _ContactGuestReference(BaseModel):
    """El invitado de un contacto se indica con EXACTAMENTE una referencia: el candidato de
    invitado que se acepta en esta misma resolución, el invitado agregado a mano (por su nombre)
    o un invitado que ya existe."""

    guest_candidate_id: int | None = None
    added_guest_name: str | None = None
    existing_guest_id: int | None = None

    @model_validator(mode="after")
    def _exactly_one_guest_reference(self):
        refs = [self.guest_candidate_id, self.added_guest_name, self.existing_guest_id]
        if sum(ref is not None for ref in refs) != 1:
            raise ValueError(
                "El contacto necesita exactamente un invitado: guest_candidate_id, "
                "added_guest_name o existing_guest_id"
            )
        return self


class ReviewContactAccept(_ContactGuestReference):
    """Acepta un contacto candidato del video y lo atribuye a un invitado."""

    candidate_id: int
    contact_type_id: int
    relationship_id: int | None = None
    value: str | None = None

    _clean_value = field_validator("value")(_clean_value)


class ReviewAddedContact(_ContactGuestReference):
    """Contacto que quien revisa captura a mano (lo vio dentro del video, no en el texto). Entra
    como contacto manual, con el video de origen."""

    contact_type_id: int
    value: str = Field(max_length=500)
    relationship_id: int | None = None

    _clean_value = field_validator("value")(_clean_value)


class ReviewResolve(BaseModel):
    """Lo que decide el humano sobre un video: aceptar (con ediciones), quitar y/o agregar
    invitados, o marcarlo "sin invitados"."""

    guests: list[ReviewGuestAccept] = []
    reject_candidate_ids: list[int] = []
    added_guests: list[ReviewAddedGuest] = []
    no_guests: bool = False
    # Programa del video y conductores de ese programa, ya revisados. Los conductores que no
    # existan en el catálogo se crean; se agregan al programa sin quitar los que ya tenía. Al
    # resolver el video se cierra su sugerencia: aceptada si se envió alguno, rechazada si no.
    program_id: int | None = None
    host_names: list[str] = []
    # Contactos del video: los que se aceptan (atribuidos a un invitado) y los que se descartan.
    # Los pendientes que no se mencionan siguen pendientes.
    contacts: list[ReviewContactAccept] = []
    reject_contact_ids: list[int] = []
    # Contactos capturados a mano (vistos dentro del video).
    added_contacts: list[ReviewAddedContact] = []

    @field_validator("host_names")
    @classmethod
    def _clean_host_names(cls, names: list[str]) -> list[str]:
        cleaned: list[str] = []
        for name in names:
            name = " ".join(name.split())
            if not name:
                raise ValueError("El nombre de un conductor no puede estar vacío")
            if name.lower() not in {c.lower() for c in cleaned}:
                cleaned.append(name)
        return cleaned


class ReviewResolveOut(BaseModel):
    video_id: int
    guest_status: str
    accepted_guest_ids: list[int]
    rejected_count: int
    program_id: int | None = None
    host_ids: list[int] = []
    accepted_contact_ids: list[int] = []
    rejected_contact_count: int = 0
    added_contact_ids: list[int] = []
