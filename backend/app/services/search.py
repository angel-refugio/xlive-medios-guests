"""Búsqueda de invitados revisados (Fase 4, paso 1). Solo lectura.

Un resultado por invitado, con sus participaciones. No depende de funciones exclusivas de
PostgreSQL: el nombre se compara con `guests.normalized_name` (sin acentos ni mayúsculas). El título
del video se compara sin importar mayúsculas pero SÍ con acentos (pendiente: columna normalizada
si la prueba con datos reales lo pide, ver `docs/PHASE4_PLAN.md`).

Los contactos solo se cuentan: nunca se devuelven ni se buscan sus valores (contactos protegidos).
Las copias de videos duplicados (📱) no aparecen en las participaciones.
"""
import logging
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.models.catalogs import ContactType
from app.models.contact import Contact
from app.models.guest import Guest, guest_category_links
from app.models.participation import Participation
from app.models.video import Video
from app.services.catalogs import normalize_name
from app.services.staging_review import duplicate_copy_clause

logger = logging.getLogger(__name__)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


class SearchInputError(ValueError):
    """Parámetros de búsqueda inválidos (rango al revés, etc.)."""


def _video_conditions(
    program_ids: list[int] | None,
    video_type_ids: list[int] | None,
    event_borough_ids: list[int] | None,
    video_id: int | None,
    published_from: date | None,
    published_to: date | None,
) -> list:
    """Condiciones sobre el video; una participación debe cumplirlas todas a la vez."""
    conditions = []
    if program_ids:
        conditions.append(Video.program_id.in_(program_ids))
    if video_type_ids:
        conditions.append(Video.video_type_id.in_(video_type_ids))
    if event_borough_ids:
        conditions.append(Video.event_borough_id.in_(event_borough_ids))
    if video_id is not None:
        conditions.append(Video.id == video_id)
    if published_from is not None:
        conditions.append(
            Video.published_at >= datetime.combine(published_from, time.min, tzinfo=timezone.utc)
        )
    if published_to is not None:
        # "hasta" incluye el día completo
        conditions.append(
            Video.published_at
            < datetime.combine(published_to + timedelta(days=1), time.min, tzinfo=timezone.utc)
        )
    return conditions


def search_guests(
    db: Session,
    *,
    q: str | None = None,
    category_ids: list[int] | None = None,
    program_ids: list[int] | None = None,
    has_contacts: bool | None = None,
    contact_type_ids: list[int] | None = None,
    published_from: date | None = None,
    published_to: date | None = None,
    # Soportados por el servicio pero ocultos en la pantalla de la primera versión (sin datos aún).
    age_min: int | None = None,
    age_max: int | None = None,
    borough_id: int | None = None,
    event_borough_ids: list[int] | None = None,
    video_type_ids: list[int] | None = None,
    video_id: int | None = None,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> tuple[list[dict], int]:
    """Invitados revisados que cumplen TODOS los filtros dados (dentro de un filtro de varias
    opciones basta con una). Devuelve (resultados de la página, total)."""
    if age_min is not None and age_max is not None and age_min > age_max:
        msg = f"El rango de edad está al revés: {age_min} > {age_max}"
        logger.warning("[app.services.search.search_guests] %s", msg)
        raise SearchInputError(msg)
    if published_from and published_to and published_from > published_to:
        msg = f"El rango de fechas está al revés: {published_from} > {published_to}"
        logger.warning("[app.services.search.search_guests] %s", msg)
        raise SearchInputError(msg)

    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    video_conds = _video_conditions(
        program_ids, video_type_ids, event_borough_ids, video_id, published_from, published_to
    )
    filters = []

    text = (q or "").strip()
    if text:
        key = normalize_name(text)
        title_match = exists().where(
            Participation.guest_id == Guest.id,
            Participation.video_id == Video.id,
            func.lower(Video.title).contains(text.casefold(), autoescape=True),
            ~duplicate_copy_clause(),
        )
        filters.append(Guest.normalized_name.contains(key, autoescape=True) | title_match)

    if category_ids:
        filters.append(exists().where(
            guest_category_links.c.guest_id == Guest.id,
            guest_category_links.c.category_id.in_(category_ids),
        ))
    if age_min is not None:
        filters.append(Guest.approx_age >= age_min)
    if age_max is not None:
        filters.append(Guest.approx_age <= age_max)
    if borough_id is not None:
        filters.append(Guest.borough_id == borough_id)

    if video_conds:
        filters.append(exists().where(
            Participation.guest_id == Guest.id,
            Participation.video_id == Video.id,
            ~duplicate_copy_clause(),
            *video_conds,
        ))

    live_contact = Contact.status != "rejected"
    if has_contacts is True:
        filters.append(exists().where(Contact.guest_id == Guest.id, live_contact))
    elif has_contacts is False:
        filters.append(~exists().where(Contact.guest_id == Guest.id, live_contact))
    if contact_type_ids:
        filters.append(exists().where(
            Contact.guest_id == Guest.id, live_contact, Contact.contact_type_id.in_(contact_type_ids)
        ))

    total = db.execute(select(func.count(Guest.id)).where(*filters)).scalar_one()
    guests = list(db.execute(
        select(Guest).where(*filters)
        .order_by(Guest.normalized_name, Guest.id)
        .limit(page_size).offset((page - 1) * page_size)
    ).scalars())
    return _build_results(db, guests, video_conds), total


def _build_results(db: Session, guests: list[Guest], video_conds: list) -> list[dict]:
    """Arma cada resultado con categorías, conteo/tipos de contacto y participaciones."""
    ids = [g.id for g in guests]
    if not ids:
        return []

    participations: dict[int, list[dict]] = {i: [] for i in ids}
    rows = db.execute(
        select(Participation.guest_id, Video)
        .join(Video, Video.id == Participation.video_id)
        .where(Participation.guest_id.in_(ids), ~duplicate_copy_clause(), *video_conds)
        .order_by(Video.published_at.is_(None), Video.published_at.desc(), Video.id.desc())
    )
    for guest_id, video in rows:
        participations[guest_id].append({
            "video_id": video.id,
            "youtube_video_id": video.youtube_video_id,
            "title": video.title,
            "published_at": video.published_at,
            "program": video.program.name if video.program else None,
            "video_type": video.video_type.name if video.video_type else None,
            "event_borough": video.event_borough.name if video.event_borough else None,
        })

    contact_types: dict[int, dict[str, int]] = {i: {} for i in ids}
    for guest_id, type_name, count in db.execute(
        select(Contact.guest_id, ContactType.name, func.count(Contact.id))
        .join(ContactType, ContactType.id == Contact.contact_type_id)
        .where(Contact.guest_id.in_(ids), Contact.status != "rejected")
        .group_by(Contact.guest_id, ContactType.name)
    ):
        contact_types[guest_id][type_name] = count

    return [
        {
            "id": g.id,
            "full_name": g.full_name,
            "status": "reviewed",
            "categories": [{"id": c.id, "name": c.name} for c in g.categories],
            "approx_age": g.approx_age,
            "borough": {"id": g.borough.id, "name": g.borough.name} if g.borough else None,
            "contact_count": sum(contact_types[g.id].values()),
            "contact_types": sorted(contact_types[g.id]),
            "participations": participations[g.id],
        }
        for g in guests
    ]
