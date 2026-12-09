"""Búsqueda de invitados (Fase 4, pasos 1 y 2). Solo lectura.

Un resultado por invitado, con sus participaciones. Alcance (`scope`):
- `reviewed` (por defecto): invitados registrados (`guests`) y sus participaciones confirmadas.
- `unreviewed`: lo que la IA propuso y nadie ha revisado (candidatos `pending` de
  `staging_guest_candidates`), agrupado por nombre normalizado. Si el nombre coincide con un
  invitado ya registrado, NO es un resultado aparte: aparece dentro de ese invitado como
  participación sin revisar (`reviewed: False`).
- `both`: las dos cosas, sin repetir al mismo invitado.

No depende de funciones exclusivas de PostgreSQL: el nombre se compara con `normalized_name` (sin
acentos ni mayúsculas). El título y la descripción del video (donde van los #hashtags) se comparan
sin importar mayúsculas pero SÍ con acentos
(pendiente: columna normalizada si la prueba con datos reales lo pide, ver `docs/PHASE4_PLAN.md`).

Los candidatos no tienen talento, edad, alcaldía ni contactos: si se filtra por alguno de esos
datos, los candidatos sin registrar quedan fuera del resultado. Los contactos solo se cuentan:
nunca se devuelven ni se buscan sus valores (contactos protegidos). Las copias de videos
duplicados (📱) no aparecen en las participaciones.

Re-contacto (Fase 6, ver `app.services.recontact`): cada invitado registrado trae su última
participación REVISADA (sin filtrar por los videos de la búsqueda: es un dato del invitado) y cuánto
tiempo lleva sin salir. El filtro `not_seen_months` deja a quienes llevan ese tiempo o más sin salir;
quien no tiene participaciones revisadas con fecha queda fuera (no hay desde cuándo contar) y los
candidatos sin registrar también.

Fichas por completar: el filtro `missing` (category, age, borough, contact) deja a los invitados a los
que les falta AL MENOS UNO de esos datos (dentro de un filtro de varias opciones basta con una). Los
candidatos sin registrar no tienen ficha y quedan fuera.
"""
import logging
import re
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import Integer, cast, exists, func, null, or_, select, union_all
from sqlalchemy.orm import Session

from app.models.catalogs import ContactType, HostAlias, Program
from app.models.contact import Contact
from app.models.guest import Guest, guest_category_links
from app.models.ingestion import StagingGuestCandidate, StagingVideoSuggestion
from app.models.participation import Participation
from app.models.video import Video
from app.services.catalogs import host_key, normalize_name, program_key
from app.services.host_names import host_index
from app.services.recontact import describe, months_ago
from app.services.staging_review import duplicate_copy_clause

logger = logging.getLogger(__name__)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
SCOPES = ("reviewed", "unreviewed", "both")
MISSING_FIELDS = ("category", "age", "borough", "contact")


class SearchInputError(ValueError):
    """Parámetros de búsqueda inválidos (rango al revés, alcance desconocido, etc.)."""


def _video_conditions(
    program_ids: list[int] | None,
    video_type_ids: list[int] | None,
    event_borough_ids: list[int] | None,
    video_id: int | None,
    published_from: date | None,
    published_to: date | None,
    proposing_ids: list[int] | None = None,
) -> list:
    """Condiciones sobre el video; una participación debe cumplirlas todas a la vez.

    `proposing_ids`: videos que proponen alguno de los programas pedidos (ver `videos_proposing`);
    cuentan solo si no tienen programa confirmado."""
    conditions = []
    if program_ids:
        by_program = Video.program_id.in_(program_ids)
        if proposing_ids:
            by_program = or_(by_program, Video.program_id.is_(None) & Video.id.in_(proposing_ids))
        conditions.append(by_program)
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


def videos_proposing(db: Session, scope: str, program_ids: list[int] | None) -> list[int]:
    """Videos cuya sugerencia pendiente propone alguno de esos programas. Con alcance "revisados" no
    cuentan las propuestas. El nombre se compara como en la revisión (`program_key`)."""
    if not program_ids or scope == "reviewed":
        return []
    keys = {program_key(n) for n in db.scalars(select(Program.name).where(Program.id.in_(program_ids)))}
    return [
        video_id
        for video_id, name in db.execute(
            select(StagingVideoSuggestion.video_id, StagingVideoSuggestion.program_name).where(
                StagingVideoSuggestion.status == "pending", StagingVideoSuggestion.program_name.is_not(None)
            )
        )
        if program_key(name) in keys
    ]


def _video_text_has(db: Session, text: str):
    """El título o la descripción del video contienen el texto (sin importar mayúsculas). Los
    #hashtags viven en la descripción, así que "#rap" y "rap" los encuentran. Una descripción
    vacía (NULL) simplemente no coincide.

    Si el texto tiene varias palabras o es el nombre de un conductor, tampoco importan espacios ni
    puntos ("dj rayas" = "DjRayas"). Si es de un conductor, valen además sus otros nombres: los de
    una sola palabra únicamente como palabra completa."""
    needle = text.casefold()
    columns = (func.lower(Video.title), func.lower(Video.description))
    clauses = [column.contains(needle, autoescape=True) for column in columns]

    index = host_index(db)
    host = index.get(host_key(text))
    names = [text]
    if host is not None:
        names += [host.name] + list(db.scalars(select(HostAlias.name).where(HostAlias.host_id == host.id)))
    for name in dict.fromkeys(n.casefold() for n in names):
        words = re.findall(r"[^\W_]+", name)
        if len(words) > 1 or (host is not None and host_key(name) == host_key(text) and words):
            compact = "".join(words)
            clauses += [
                func.replace(func.replace(column, " ", ""), ".", "").contains(compact, autoescape=True)
                for column in columns
            ]
        elif host is not None and words:
            pattern = rf"(^|[^0-9a-záéíóúüñ]){re.escape(words[0])}($|[^0-9a-záéíóúüñ])"
            clauses += [column.regexp_match(pattern) for column in columns]
    return or_(*clauses)


def _not_copy_clause(db: Session):
    """Condición "el video no es copia de un duplicado".

    Las copias se buscan UNA vez por consulta y se excluyen por id: evaluar `duplicate_copy_clause`
    para cada fila de un EXISTS anidado hace la búsqueda lenta con miles de videos.
    """
    copy_ids = list(db.execute(select(Video.id).where(duplicate_copy_clause())).scalars())
    return Video.id.not_in(copy_ids)


def _pending_candidate_of_guest(not_copy, *conditions):
    """Existe un candidato pendiente con el nombre del invitado, en un video que no es copia."""
    return exists().where(
        StagingGuestCandidate.normalized_name == Guest.normalized_name,
        StagingGuestCandidate.status == "pending",
        StagingGuestCandidate.video_id == Video.id,
        not_copy,
        *conditions,
    )


def search_guests(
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
    age_min: int | None = None,
    age_max: int | None = None,
    borough_id: int | None = None,
    event_borough_ids: list[int] | None = None,
    video_type_ids: list[int] | None = None,
    video_id: int | None = None,
    not_seen_months: int | None = None,
    missing: list[str] | None = None,
    today: date | None = None,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> tuple[list[dict], int]:
    """Invitados que cumplen TODOS los filtros dados (dentro de un filtro de varias opciones basta
    con una). Devuelve (resultados de la página, total)."""
    if scope not in SCOPES:
        msg = f"Alcance desconocido: {scope!r} (usa {', '.join(SCOPES)})"
        logger.warning("[app.services.search.search_guests] %s", msg)
        raise SearchInputError(msg)
    if age_min is not None and age_max is not None and age_min > age_max:
        msg = f"El rango de edad está al revés: {age_min} > {age_max}"
        logger.warning("[app.services.search.search_guests] %s", msg)
        raise SearchInputError(msg)
    if published_from and published_to and published_from > published_to:
        msg = f"El rango de fechas está al revés: {published_from} > {published_to}"
        logger.warning("[app.services.search.search_guests] %s", msg)
        raise SearchInputError(msg)
    if not_seen_months is not None and not_seen_months < 1:
        msg = f"'Sin salir hace' debe ser de al menos 1 mes: {not_seen_months}"
        logger.warning("[app.services.search.search_guests] %s", msg)
        raise SearchInputError(msg)
    unknown = [m for m in (missing or []) if m not in MISSING_FIELDS]
    if unknown:
        msg = f"Dato desconocido en 'falta': {unknown} (usa {', '.join(MISSING_FIELDS)})"
        logger.warning("[app.services.search.search_guests] %s", msg)
        raise SearchInputError(msg)

    today = today or date.today()
    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    video_conds = _video_conditions(
        program_ids, video_type_ids, event_borough_ids, video_id, published_from, published_to,
        videos_proposing(db, scope, program_ids),
    )
    text = (q or "").strip()
    key = normalize_name(text) if text else ""
    with_candidates = scope != "reviewed"

    not_copy = _not_copy_clause(db)
    in_video = _video_text_has(db, text) if text else None
    guest_filters = _guest_filters(
        in_video, not_copy, scope, text, key, category_ids, age_min, age_max, borough_id, has_contacts,
        contact_type_ids, video_conds, not_seen_months, today, missing,
    )
    guest_keys = select(
        Guest.normalized_name.label("sort_key"), Guest.id.label("guest_id")
    ).where(*guest_filters)

    # Candidatos sin invitado registrado: no tienen talento, edad, alcaldía ni contactos.
    candidates_apply = with_candidates and not (
        category_ids or age_min is not None or age_max is not None or borough_id is not None
        or contact_type_ids or has_contacts is True or not_seen_months is not None
        or bool(missing)
    )
    if candidates_apply:
        cand_filters = [
            StagingGuestCandidate.status == "pending",
            not_copy,
            ~exists().where(Guest.normalized_name == StagingGuestCandidate.normalized_name),
            *video_conds,
        ]
        if text:
            cand_filters.append(
                StagingGuestCandidate.normalized_name.contains(key, autoescape=True)
                | _video_text_has(db, text)
            )
        unregistered_keys = (
            select(
                StagingGuestCandidate.normalized_name.label("sort_key"),
                cast(null(), Integer).label("guest_id"),
            )
            .join(Video, Video.id == StagingGuestCandidate.video_id)
            .where(*cand_filters)
            .group_by(StagingGuestCandidate.normalized_name)
        )
        keys = union_all(guest_keys, unregistered_keys).subquery()
    else:
        keys = guest_keys.subquery()

    total = db.execute(select(func.count()).select_from(keys)).scalar_one()
    page_rows = db.execute(
        select(keys.c.sort_key, keys.c.guest_id)
        # Primero los invitados revisados (registrados) y después los propuestos; cada grupo por nombre.
        .order_by(keys.c.guest_id.is_(None), keys.c.sort_key, keys.c.guest_id)
        .limit(page_size).offset((page - 1) * page_size)
    ).all()
    results = _build_results(db, page_rows, scope, video_conds, not_copy, today)
    proposed = proposed_programs(db, [p["video_id"] for r in results for p in r["participations"]])
    for result in results:  # orden estable: las revisadas primero, sin cambiar el orden por fecha
        for item in result["participations"]:
            item["proposed_program"] = None if item["program"] else proposed.get(item["video_id"])
        result["participations"].sort(key=lambda p: not p["reviewed"])
    return results, total


def _last_participation(not_copy):
    """Fecha del video más reciente con participación revisada del invitado (subconsulta por invitado)."""
    return (
        select(func.max(Video.published_at))
        .join(Participation, Participation.video_id == Video.id)
        .where(Participation.guest_id == Guest.id, not_copy)
        .correlate(Guest)
        .scalar_subquery()
    )


def _guest_filters(
    in_video, not_copy, scope, text, key, category_ids, age_min, age_max, borough_id, has_contacts,
    contact_type_ids, video_conds, not_seen_months=None, today=None, missing=None,
) -> list:
    """Condiciones sobre `guests` para el alcance dado."""
    filters = []
    if text:
        real_title = exists().where(
            Participation.guest_id == Guest.id,
            Participation.video_id == Video.id,
            in_video,
            not_copy,
        )
        matches = [Guest.normalized_name.contains(key, autoescape=True), real_title]
        if scope != "reviewed":
            matches.append(_pending_candidate_of_guest(not_copy, in_video))
        filters.append(or_(*matches))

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

    real = exists().where(
        Participation.guest_id == Guest.id,
        Participation.video_id == Video.id,
        not_copy,
        *video_conds,
    )
    if scope == "reviewed":
        if video_conds:
            filters.append(real)
    elif scope == "unreviewed":
        filters.append(_pending_candidate_of_guest(not_copy, *video_conds))
    elif video_conds:  # both
        filters.append(or_(real, _pending_candidate_of_guest(not_copy, *video_conds)))

    if not_seen_months is not None:
        # Última participación en o antes de la fecha de corte (el día de corte se incluye completo).
        cutoff = months_ago(today, not_seen_months) + timedelta(days=1)
        filters.append(
            _last_participation(not_copy) < datetime.combine(cutoff, time.min, tzinfo=timezone.utc)
        )

    live_contact = Contact.status != "rejected"
    if missing:
        gaps = {
            "category": ~exists().where(guest_category_links.c.guest_id == Guest.id),
            "age": Guest.approx_age.is_(None),
            "borough": Guest.borough_id.is_(None),
            "contact": ~exists().where(Contact.guest_id == Guest.id, live_contact),
        }
        filters.append(or_(*(gaps[m] for m in dict.fromkeys(missing))))
    if has_contacts is True:
        filters.append(exists().where(Contact.guest_id == Guest.id, live_contact))
    elif has_contacts is False:
        filters.append(~exists().where(Contact.guest_id == Guest.id, live_contact))
    if contact_type_ids:
        filters.append(exists().where(
            Contact.guest_id == Guest.id, live_contact, Contact.contact_type_id.in_(contact_type_ids)
        ))
    return filters


def proposed_programs(db: Session, video_ids: list[int]) -> dict[int, str]:
    """Programa que propone la ingesta para cada video con sugerencia pendiente (del catálogo o nuevo)."""
    result: dict[int, str] = {}
    ids = list(dict.fromkeys(video_ids))
    for start in range(0, len(ids), 500):
        for video_id, name, new_name in db.execute(
            select(
                StagingVideoSuggestion.video_id, StagingVideoSuggestion.program_name,
                StagingVideoSuggestion.new_program_name,
            ).where(
                StagingVideoSuggestion.video_id.in_(ids[start:start + 500]),
                StagingVideoSuggestion.status == "pending",
            )
        ):
            if name or new_name:
                result[video_id] = name or new_name
    return result


def _participation(video: Video, reviewed: bool) -> dict:
    return {
        "video_id": video.id,
        "youtube_video_id": video.youtube_video_id,
        "title": video.title,
        "published_at": video.published_at,
        "program": video.program.name if video.program else None,
        "video_type": video.video_type.name if video.video_type else None,
        "event_borough": video.event_borough.name if video.event_borough else None,
        "reviewed": reviewed,
    }


def _newest_first(items: list[dict]) -> list[dict]:
    """Más reciente primero; los videos sin fecha al final (igual en PostgreSQL y SQLite)."""
    by_id = sorted(items, key=lambda p: p["video_id"], reverse=True)
    dated = sorted((p for p in by_id if p["published_at"] is not None),
                   key=lambda p: p["published_at"], reverse=True)
    return dated + [p for p in by_id if p["published_at"] is None]


def _build_results(
    db: Session, page_rows: list, scope: str, video_conds: list, not_copy, today: date
) -> list[dict]:
    """Arma cada resultado de la página: invitados registrados y candidatos sin registrar."""
    guest_ids = [gid for _key, gid in page_rows if gid is not None]
    guests = {
        g.id: g for g in db.execute(select(Guest).where(Guest.id.in_(guest_ids))).scalars()
    } if guest_ids else {}

    participations: dict[int, list[dict]] = {gid: [] for gid in guest_ids}
    if guest_ids and scope != "unreviewed":
        for guest_id, video in db.execute(
            select(Participation.guest_id, Video)
            .join(Video, Video.id == Participation.video_id)
            .where(Participation.guest_id.in_(guest_ids), not_copy, *video_conds)
        ):
            participations[guest_id].append(_participation(video, reviewed=True))

    # Candidatos pendientes: de los invitados registrados (participación sin revisar) y de los
    # nombres sin registrar de la página.
    keys_to_guest_ids: dict[str, list[int]] = {}
    for gid in guest_ids:
        keys_to_guest_ids.setdefault(guests[gid].normalized_name, []).append(gid)
    unregistered_keys = [k for k, gid in page_rows if gid is None]
    pending_by_key: dict[str, dict[int, tuple[Video, float]]] = {}
    names_by_key: dict[str, tuple[float, str]] = {}
    wanted = set(unregistered_keys) | (set(keys_to_guest_ids) if scope != "reviewed" else set())
    if wanted:
        for cand_key, name, confidence, video in db.execute(
            select(
                StagingGuestCandidate.normalized_name, StagingGuestCandidate.extracted_name,
                StagingGuestCandidate.adjusted_confidence, Video,
            )
            .join(Video, Video.id == StagingGuestCandidate.video_id)
            .where(
                StagingGuestCandidate.normalized_name.in_(wanted),
                StagingGuestCandidate.status == "pending",
                not_copy,
                *video_conds,
            )
            .order_by(StagingGuestCandidate.adjusted_confidence.desc(), StagingGuestCandidate.id)
        ):
            pending_by_key.setdefault(cand_key, {}).setdefault(video.id, (video, confidence))
            if cand_key not in names_by_key or confidence > names_by_key[cand_key][0]:
                names_by_key[cand_key] = (confidence, name)

    for cand_key, gids in keys_to_guest_ids.items():
        for gid in gids:
            seen = {p["video_id"] for p in participations[gid]}
            for video_id, (video, _conf) in pending_by_key.get(cand_key, {}).items():
                if video_id not in seen:
                    participations[gid].append(_participation(video, reviewed=False))

    # Última participación revisada de cada invitado (no depende de los filtros de video de la búsqueda).
    last_by_guest: dict[int, datetime | None] = {}
    if guest_ids:
        last_by_guest = dict(db.execute(
            select(Participation.guest_id, func.max(Video.published_at))
            .join(Video, Video.id == Participation.video_id)
            .where(Participation.guest_id.in_(guest_ids), not_copy)
            .group_by(Participation.guest_id)
        ).all())

    contact_types: dict[int, dict[str, int]] = {gid: {} for gid in guest_ids}
    if guest_ids:
        for guest_id, type_name, count in db.execute(
            select(Contact.guest_id, ContactType.name, func.count(Contact.id))
            .join(ContactType, ContactType.id == Contact.contact_type_id)
            .where(Contact.guest_id.in_(guest_ids), Contact.status != "rejected")
            .group_by(Contact.guest_id, ContactType.name)
        ):
            contact_types[guest_id][type_name] = count

    results = []
    for row_key, gid in page_rows:
        if gid is not None:
            g = guests[gid]
            results.append({
                "id": g.id,
                "full_name": g.full_name,
                "status": "reviewed",
                "categories": [{"id": c.id, "name": c.name} for c in g.categories],
                "approx_age": g.approx_age,
                "borough": {"id": g.borough.id, "name": g.borough.name} if g.borough else None,
                "contact_count": sum(contact_types[gid].values()),
                "contact_types": sorted(contact_types[gid]),
                **describe(last_by_guest.get(gid), today),
                "participations": _newest_first(participations[gid]),
            })
        else:
            results.append({
                "id": None,
                "full_name": names_by_key[row_key][1],
                "status": "unreviewed",
                "categories": [],
                "approx_age": None,
                "borough": None,
                "contact_count": 0,
                "contact_types": [],
                **describe(None, today),
                "participations": _newest_first([
                    _participation(video, reviewed=False)
                    for video, _conf in pending_by_key[row_key].values()
                ]),
            })
    return results
