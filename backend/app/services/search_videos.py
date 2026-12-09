"""Búsqueda por video (Fase 4, vista "Por video"). Solo lectura.

Cada resultado es un video con sus invitados. Misma lógica de alcance que `app.services.search`:
- `reviewed`: videos con participaciones confirmadas; muestra esos invitados.
- `unreviewed`: videos con invitados propuestos por la IA (candidatos `pending`).
- `both`: las dos cosas.

Un candidato cuyo nombre coincide con un invitado registrado aparece como ese invitado, con la
participación marcada `reviewed: False`. Los filtros de invitado (talento, contacto, texto) piden
que el video tenga AL MENOS UN invitado que los cumpla; el video muestra a todos sus invitados.
Los contactos solo se cuentan: nunca se devuelven sus valores. Las copias de videos duplicados (📱)
no aparecen.
"""
import logging
from datetime import date

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session

from app.models.contact import Contact
from app.models.guest import Guest, guest_category_links
from app.models.ingestion import StagingGuestCandidate
from app.models.participation import Participation
from app.models.video import Video
from app.services.catalogs import normalize_name
from app.services.search import (
    DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, SCOPES, SearchInputError, _not_copy_clause, _video_text_has,
    _video_conditions, proposed_programs,
    videos_proposing,
)

logger = logging.getLogger(__name__)


def _pending_of(*conditions):
    """Candidato pendiente del video (correlacionado con `Video`)."""
    return (
        StagingGuestCandidate.video_id == Video.id,
        StagingGuestCandidate.status == "pending",
        *conditions,
    )


def search_videos(
    db: Session,
    *,
    scope: str = "reviewed",
    q: str | None = None,
    category_ids: list[int] | None = None,
    program_ids: list[int] | None = None,
    has_contacts: bool | None = None,
    contact_type_ids: list[int] | None = None,
    published_from: date | None = None,
    published_to: date | None = None,
    # Soportados por el servicio pero ocultos en la pantalla de la primera versión (sin datos aún).
    event_borough_ids: list[int] | None = None,
    video_type_ids: list[int] | None = None,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> tuple[list[dict], int]:
    """Videos que cumplen TODOS los filtros dados. Devuelve (resultados de la página, total)."""
    if scope not in SCOPES:
        msg = f"Alcance desconocido: {scope!r} (usa {', '.join(SCOPES)})"
        logger.warning("[app.services.search_videos.search_videos] %s", msg)
        raise SearchInputError(msg)
    if published_from and published_to and published_from > published_to:
        msg = f"El rango de fechas está al revés: {published_from} > {published_to}"
        logger.warning("[app.services.search_videos.search_videos] %s", msg)
        raise SearchInputError(msg)

    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    text = (q or "").strip()
    key = normalize_name(text) if text else ""

    filters = [
        _not_copy_clause(db),
        *_video_conditions(
            program_ids, video_type_ids, event_borough_ids, None, published_from, published_to,
            videos_proposing(db, scope, program_ids),
        ),
        _slots_clause(_video_text_has(db, text) if text else None, scope, text, key, category_ids, has_contacts, contact_type_ids),
    ]
    if has_contacts is False:
        # "Sin contacto": ningún invitado confirmado del video tiene contactos.
        filters.append(~exists().where(
            Participation.video_id == Video.id,
            Contact.guest_id == Participation.guest_id,
            Contact.status != "rejected",
        ))

    total = db.execute(select(func.count(Video.id)).where(*filters)).scalar_one()
    videos = list(db.execute(
        select(Video).where(*filters)
        # Primero los videos revisados (con participaciones confirmadas), después el resto.
        .order_by(
            exists().where(Participation.video_id == Video.id).desc(),
            Video.published_at.is_(None), Video.published_at.desc(), Video.id.desc(),
        )
        .limit(page_size).offset((page - 1) * page_size)
    ).scalars())
    return _build_results(db, videos, scope), total


def _slots_clause(in_video, scope, text, key, category_ids, has_contacts, contact_type_ids):
    """El video tiene al menos un invitado (confirmado o propuesto) que cumple los filtros de
    invitado. Con texto, basta que coincida el título del video o el nombre de ese invitado."""

    def guest_conditions() -> list:
        conditions = []
        if category_ids:
            conditions.append(exists().where(
                guest_category_links.c.guest_id == Guest.id,
                guest_category_links.c.category_id.in_(category_ids),
            ))
        if has_contacts is True:
            conditions.append(exists().where(Contact.guest_id == Guest.id, Contact.status != "rejected"))
        if contact_type_ids:
            conditions.append(exists().where(
                Contact.guest_id == Guest.id, Contact.status != "rejected",
                Contact.contact_type_id.in_(contact_type_ids),
            ))
        return conditions

    # Los candidatos sin invitado registrado no tienen talento ni contactos.
    pure_allowed = not (category_ids or contact_type_ids or has_contacts is True)

    def slots(by_name: bool):
        name_guest = [Guest.normalized_name.contains(key, autoescape=True)] if by_name else []
        name_candidate = (
            [StagingGuestCandidate.normalized_name.contains(key, autoescape=True)] if by_name else []
        )
        options = []
        if scope != "unreviewed":
            options.append(exists().where(
                Participation.video_id == Video.id, Participation.guest_id == Guest.id,
                *guest_conditions(), *name_guest,
            ))
        if scope != "reviewed":
            options.append(exists().where(
                *_pending_of(StagingGuestCandidate.normalized_name == Guest.normalized_name),
                *guest_conditions(), *name_guest,
            ))
            if pure_allowed:
                options.append(exists().where(
                    *_pending_of(
                        ~exists().where(Guest.normalized_name == StagingGuestCandidate.normalized_name)
                    ),
                    *name_candidate,
                ))
        return or_(*options)

    if not text:
        return slots(by_name=False)
    return or_(and_(in_video, slots(by_name=False)), slots(by_name=True))


def _build_results(db: Session, videos: list[Video], scope: str) -> list[dict]:
    """Arma cada video con sus invitados confirmados y propuestos."""
    ids = [v.id for v in videos]
    if not ids:
        return []

    guests_by_video: dict[int, list[dict]] = {i: [] for i in ids}
    if scope != "unreviewed":
        for video_id, guest in db.execute(
            select(Participation.video_id, Guest)
            .join(Guest, Guest.id == Participation.guest_id)
            .where(Participation.video_id.in_(ids))
            .order_by(Guest.normalized_name, Guest.id)
        ):
            guests_by_video[video_id].append(_guest_item(guest, reviewed=True))

    if scope != "reviewed":
        pending: dict[int, dict[str, tuple[float, str]]] = {i: {} for i in ids}
        for video_id, cand_key, name, confidence in db.execute(
            select(
                StagingGuestCandidate.video_id, StagingGuestCandidate.normalized_name,
                StagingGuestCandidate.extracted_name, StagingGuestCandidate.adjusted_confidence,
            ).where(StagingGuestCandidate.video_id.in_(ids), StagingGuestCandidate.status == "pending")
        ):
            best = pending[video_id].get(cand_key)
            if best is None or confidence > best[0]:
                pending[video_id][cand_key] = (confidence, name)
        keys = {k for by_key in pending.values() for k in by_key}
        registered = {
            g.normalized_name: g
            for g in db.execute(select(Guest).where(Guest.normalized_name.in_(keys))).scalars()
        } if keys else {}
        for video_id, by_key in pending.items():
            already = {g["id"] for g in guests_by_video[video_id] if g["id"] is not None}
            for cand_key, (_confidence, name) in sorted(by_key.items()):
                guest = registered.get(cand_key)
                if guest is not None:
                    if guest.id not in already:
                        guests_by_video[video_id].append(_guest_item(guest, reviewed=False))
                else:
                    guests_by_video[video_id].append({
                        "id": None, "full_name": name, "status": "unreviewed", "reviewed": False,
                        "categories": [], "contact_count": 0,
                    })

    shown_ids = {g["id"] for items in guests_by_video.values() for g in items if g["id"] is not None}
    contact_counts = dict(db.execute(
        select(Contact.guest_id, func.count(Contact.id))
        .where(Contact.guest_id.in_(shown_ids), Contact.status != "rejected")
        .group_by(Contact.guest_id)
    ).all()) if shown_ids else {}
    for items in guests_by_video.values():
        for item in items:
            if item["id"] is not None:
                item["contact_count"] = contact_counts.get(item["id"], 0)

    proposed = proposed_programs(db, ids)
    return [
        {
            "id": v.id,
            "youtube_video_id": v.youtube_video_id,
            "title": v.title,
            "published_at": v.published_at,
            "duration_seconds": v.duration_seconds,
            "program": v.program.name if v.program else None,
            "proposed_program": None if v.program else proposed.get(v.id),
            "video_type": v.video_type.name if v.video_type else None,
            "event_borough": v.event_borough.name if v.event_borough else None,
            "guests": guests_by_video[v.id],
        }
        for v in videos
    ]


def _guest_item(guest: Guest, reviewed: bool) -> dict:
    return {
        "id": guest.id,
        "full_name": guest.full_name,
        "status": "reviewed",
        # De ESTA participación: False = la propone la IA y nadie la ha revisado.
        "reviewed": reviewed,
        "categories": [c.name for c in guest.categories],
        "contact_count": 0,  # se completa con una sola consulta para todos los invitados
    }
