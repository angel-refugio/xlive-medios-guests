"""Staging Review por video: lista de videos con sus candidatos y resolución en un solo paso.

Reutiliza `app.services.staging` (aceptar/rechazar un candidato) para no duplicar validaciones:
aceptar crea o vincula un `Guest` y su `Participation`; nada se vuelve dato final sin que un
humano lo apruebe. Un video entra a la revisión cuando ya lo procesó la ingesta
(`last_ingested_at`).
"""
import logging
from datetime import datetime, timezone

from sqlalchemy import and_, exists, func, or_, select
from sqlalchemy.orm import Session, aliased, selectinload

from app.models.catalogs import ContactRelationship, ContactType, GuestCategory, Host, Program
from app.models.contact import Contact, normalize_contact_value
from app.models.guest import Guest
from app.models.ingestion import (
    StagingContactCandidate, StagingGuestCandidate, StagingVideoSuggestion,
)
from app.models.participation import Participation
from app.models.video import Video, VideoHost
from app.services.host_names import host_index, official_names
from app.schemas.catalogs import CatalogCreate
from app.schemas.contacts import ContactCreate
from app.schemas.guests import GuestCreate
from app.schemas.participations import ParticipationCreate
from app.schemas.staging import (
    ContactCandidateAccept, GuestCandidateAccept, ReviewContactCandidate, ReviewResolve,
)
from app.services import catalogs as catalogs_service
from app.services import contacts as contacts_service
from app.services import duplicates
from app.services import guests as guests_service
from app.services import participations as participations_service
from app.services import staging as staging_service
from app.services.catalogs import normalize_name, program_key, host_key
from app.services.claude_import import suggest_contact_type_id
from app.services.contacts import ContactDuplicateError
from app.services.guests import InvalidReferenceError
from app.services.participations import ParticipationDuplicateError
from app.services.videos import VideoNotFoundError

logger = logging.getLogger(__name__)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
REVIEW_FILTERS = (
    "pending", "with_guests", "with_contacts", "doubtful_contacts", "no_candidates", "no_guests", "short",
    "reviewed", "duplicates",
)
# Menos de este tiempo el video es casi seguro un intro: solo aporta el título. Un video sin
# duración guardada (None) no cuenta como corto; uno con 0 s sí (suele ser una duración que
# YouTube aún no había fijado al sincronizar).
SHORT_VIDEO_SECONDS = 60


class ReviewInputError(ValueError):
    """La resolución enviada no es coherente (candidato de otro video, contradicciones…)."""


def _pending_guest_exists():
    return exists().where(
        StagingGuestCandidate.video_id == Video.id, StagingGuestCandidate.status == "pending"
    )


def _pending_contact_exists():
    return exists().where(
        StagingContactCandidate.video_id == Video.id, StagingContactCandidate.status == "pending"
    )


def _pending_suggestion_exists():
    return exists().where(
        StagingVideoSuggestion.video_id == Video.id, StagingVideoSuggestion.status == "pending"
    )


MOBILE_MARK = duplicates.MOBILE_MARK


def _duplicate_copy_clause():
    """El video es la COPIA de un par de posibles duplicados y no la que se conserva.

    El canal sube el mismo video dos veces, una con 📱 al final del título, y la ingesta los marca
    entre sí (`duplicates.reconcile`). Se conserva el que no tiene 📱; si los dos son iguales en
    eso, el de menor id. La copia no se borra: sale de la cola de revisión y se consulta en
    "Posibles duplicados". El enlace cuenta en CUALQUIER sentido (A apunta a B o B apunta a A), así
    que da igual cuál de los dos llegó primero.
    """
    original = aliased(Video)
    mobile = Video.title.contains(MOBILE_MARK)
    original_mobile = original.title.contains(MOBILE_MARK)
    return exists().where(
        original.id != Video.id,
        or_(
            original.id == Video.possible_duplicate_of_video_id,
            original.possible_duplicate_of_video_id == Video.id,
        ),
        or_(
            and_(mobile, ~original_mobile),
            and_(or_(and_(mobile, original_mobile), and_(~mobile, ~original_mobile)),
                 Video.id > original.id),
        ),
    )


def _short_clause():
    """Video de menos de un minuto (posible intro) que aún no se revisa. Va a su propio filtro y sale
    de los demás; al marcarlo "sin invitados" (o aceptarlo) deja de contar como corto pendiente y
    se comporta como cualquier video, así el contador del chip baja al ir resolviéndolos."""
    return and_(
        Video.duration_seconds.is_not(None), Video.duration_seconds < SHORT_VIDEO_SECONDS,
        Video.guest_status == "pending",
    )


def _filter_clause(review_filter: str):
    if review_filter == "pending":
        # Pendiente = invitados candidatos o una sugerencia de programa/conductores sin revisar.
        return or_(_pending_guest_exists(), _pending_suggestion_exists())
    if review_filter == "with_guests":
        # Solo videos con al menos un invitado candidato sin revisar (sin los que traen únicamente programa/conductor).
        return _pending_guest_exists()
    if review_filter == "with_contacts":
        return _pending_contact_exists()
    if review_filter == "doubtful_contacts":
        return exists().where(
            StagingContactCandidate.video_id == Video.id,
            StagingContactCandidate.status == "pending",
            StagingContactCandidate.doubtful.is_(True),
        )
    if review_filter == "no_candidates":
        return (
            ~_pending_guest_exists() & ~_pending_contact_exists() & ~_pending_suggestion_exists()
            & (Video.guest_status == "pending")
        )
    if review_filter == "no_guests":
        return Video.guest_status == "no_guests"
    if review_filter == "short":
        return _short_clause()
    if review_filter == "reviewed":
        # Videos con invitados ya aceptados (los "sin invitados" tienen su propio filtro).
        return Video.guest_status == "has_guests"
    if review_filter == "duplicates":
        return _duplicate_copy_clause()
    msg = f"Filtro de revisión desconocido: {review_filter!r}"
    logger.error("[app.services.staging_review._filter_clause] %s", msg)
    raise ReviewInputError(msg)


# Nombre público: la búsqueda (Fase 4) oculta también las copias de duplicados.
duplicate_copy_clause = _duplicate_copy_clause


def _base_filters(review_filter: str, q: str | None) -> list:
    filters = [Video.last_ingested_at.is_not(None), _filter_clause(review_filter)]
    if review_filter != "duplicates":
        filters.append(~_duplicate_copy_clause())   # las copias no se revisan
    if review_filter != "short":
        filters.append(~_short_clause())            # los cortos se revisan aparte
    if q and q.strip():
        filters.append(Video.title.ilike(f"%{q.strip()}%"))
    return filters


def review_counts(db: Session, q: str | None = None) -> dict[str, int]:
    """Contador de videos por filtro (respeta la búsqueda `q`)."""
    return {
        name: db.execute(select(func.count(Video.id)).where(*_base_filters(name, q))).scalar_one()
        for name in REVIEW_FILTERS
    }


def list_review_videos(
    db: Session, review_filter: str = "pending", q: str | None = None, page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> tuple[list[dict], int]:
    """Videos del filtro, con sus candidatos PENDIENTES (invitados por confianza, contactos)."""
    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    filters = _base_filters(review_filter, q)
    total = db.execute(select(func.count(Video.id)).where(*filters)).scalar_one()
    videos = list(db.execute(
        select(Video).where(*filters)
        .order_by(Video.published_at.desc().nulls_last(), Video.id.desc())
        .limit(page_size).offset((page - 1) * page_size)
    ).scalars())
    ids = [v.id for v in videos]
    copy_ids = set(db.execute(
        select(Video.id).where(Video.id.in_(ids), _duplicate_copy_clause())
    ).scalars()) if ids else set()

    guests_by_video: dict[int, list] = {i: [] for i in ids}
    contacts_by_video: dict[int, list] = {i: [] for i in ids}
    participants_by_video: dict[int, list] = {i: [] for i in ids}
    contact_types = [
        (row.id, row.name) for row in db.execute(
            select(ContactType.id, ContactType.name).where(ContactType.is_active.is_(True))
        )
    ]
    if ids:
        for cand in db.execute(
            select(StagingGuestCandidate)
            .where(StagingGuestCandidate.video_id.in_(ids), StagingGuestCandidate.status == "pending")
            .order_by(StagingGuestCandidate.adjusted_confidence.desc(), StagingGuestCandidate.id)
        ).scalars():
            guests_by_video[cand.video_id].append(cand)
        for cand in db.execute(
            select(StagingContactCandidate)
            .where(StagingContactCandidate.video_id.in_(ids), StagingContactCandidate.status == "pending")
            .order_by(StagingContactCandidate.id)
        ).scalars():
            data = ReviewContactCandidate.model_validate(cand).model_dump()
            data["suggested_contact_type_id"] = suggest_contact_type_id(cand.type_hint, contact_types)
            contacts_by_video[cand.video_id].append(data)
        for video_id, guest_id, full_name in db.execute(
            select(Participation.video_id, Guest.id, Guest.full_name)
            .join(Guest, Guest.id == Participation.guest_id)
            .where(Participation.video_id.in_(ids)).order_by(Guest.full_name)
        ):
            participants_by_video[video_id].append({"id": guest_id, "full_name": full_name})

    suggestions = {
        sug.video_id: sug for sug in db.execute(
            select(StagingVideoSuggestion).where(
                StagingVideoSuggestion.video_id.in_(ids), StagingVideoSuggestion.status == "pending"
            )
        ).scalars()
    } if ids else {}
    program_id_by_name = {
        program_key(p.name): p.id
        for p in db.execute(select(Program).where(Program.is_active.is_(True))).scalars()
    }

    hosts_index = host_index(db)

    def suggested_program_id(suggestion) -> int | None:
        if suggestion is None or not suggestion.program_name:
            return None
        return program_id_by_name.get(program_key(suggestion.program_name))

    # Conductores del catálogo de los programas que aparecen: el asignado y el sugerido.
    program_ids = {v.program_id for v in videos if v.program_id is not None}
    program_ids |= {pid for pid in map(suggested_program_id, suggestions.values()) if pid is not None}
    host_names_by_program = {
        program.id: sorted(h.name for h in program.hosts if h.is_active)
        for program in db.execute(
            select(Program).where(Program.id.in_(program_ids)).options(selectinload(Program.hosts))
        ).scalars()
    } if program_ids else {}

    items = []
    for v in videos:
        suggestion = suggestions.get(v.id)
        suggested_id = suggested_program_id(suggestion)
        suggested_hosts = official_names(hosts_index, suggestion.host_names or []) if suggestion else []
        # Habituales para un clic: los de la serie guardados en la sugerencia más los del catálogo
        # del programa (asignado o sugerido), sin repetir los que el texto ya menciona.
        usual: list[str] = []
        taken = {host_key(n) for n in suggested_hosts}
        candidates = [
            *(suggestion.usual_host_names or [] if suggestion else []),
            *host_names_by_program.get(v.program_id or suggested_id, []),
        ]
        for name in official_names(hosts_index, candidates):
            if host_key(name) not in taken:
                taken.add(host_key(name))
                usual.append(name)
        items.append({
            "id": v.id, "youtube_video_id": v.youtube_video_id, "title": v.title,
            "description": v.description, "published_at": v.published_at,
            "guest_status": v.guest_status,
            "possible_duplicate_of_video_id": v.possible_duplicate_of_video_id,
            "is_duplicate_copy": v.id in copy_ids,
            "program_id": v.program_id,
            "suggested_program_id": suggested_id,
            "suggested_host_names": suggested_hosts,
            "program_host_names": host_names_by_program.get(v.program_id, []),
            "doubtful_names": list(suggestion.doubtful_names or []) if suggestion else [],
            "usual_host_names": usual,
            "guest_candidates": guests_by_video[v.id],
            "contact_candidates": contacts_by_video[v.id],
            "participants": participants_by_video[v.id],
        })
    return items, total


def _find_exact_guest(db: Session, name: str) -> Guest | None:
    """Invitado existente con el mismo nombre (sin acentos ni mayúsculas): se vincula solo, para
    no duplicar (FR-001). Los nombres solo parecidos NO se vinculan solos."""
    key = normalize_name(name)
    for guest in db.execute(select(Guest)).scalars():
        if normalize_name(guest.full_name) == key:
            return guest
    return None


def _link_participation(db: Session, guest_id: int, video_id: int) -> None:
    try:
        participations_service.create_participation(db, guest_id, ParticipationCreate(video_id=video_id))
    except ParticipationDuplicateError:
        logger.info(
            "[app.services.staging_review._link_participation] %s ya participaba en el video %s",
            guest_id, video_id,
        )


def _validated_pending(db: Session, video_id: int, candidate_id: int) -> StagingGuestCandidate:
    candidate = staging_service.get_guest_candidate(db, candidate_id)  # 404 si no existe
    if candidate.video_id != video_id:
        msg = f"El candidato {candidate_id} no pertenece al video {video_id}"
        logger.warning("[app.services.staging_review._validated_pending] %s", msg)
        raise ReviewInputError(msg)
    staging_service._ensure_pending(candidate, "invitado")  # 409 si ya se revisó
    return candidate


def _validated_program_and_hosts(
    db: Session, video: Video, data: ReviewResolve,
) -> tuple[Program | None, list[tuple[str, Host | None]]]:
    """Valida el programa y los conductores ANTES de escribir. Los conductores son del programa:
    sin programa (el que se envía o el que el video ya tiene) no hay dónde guardarlos."""
    program = None
    if data.program_id is not None:
        program = db.get(Program, data.program_id)
        if program is None or (not program.is_active and program.id != video.program_id):
            msg = f"El programa {data.program_id} no existe o está desactivado"
            logger.warning("[app.services.staging_review._validated_program_and_hosts] %s", msg)
            raise InvalidReferenceError(msg)
    host_plan: list[tuple[str, Host | None]] = []
    if data.host_names:
        target = program or (db.get(Program, video.program_id) if video.program_id else None)
        if target is None:
            msg = "Para guardar conductores elige primero el programa del video"
            logger.warning("[app.services.staging_review._validated_program_and_hosts] %s", msg)
            raise ReviewInputError(msg)
        index = host_index(db)
        for name in data.host_names:
            host = index.get(host_key(name))
            if host is not None and not host.is_active:
                msg = f"El conductor {name!r} está desactivado en el catálogo"
                logger.warning("[app.services.staging_review._validated_program_and_hosts] %s", msg)
                raise ReviewInputError(msg)
            host_plan.append((name, host))
    return program, host_plan


def _apply_program_and_hosts(
    db: Session, video: Video, program: Program | None, host_plan: list[tuple[str, Host | None]],
) -> list[int]:
    """Asigna el programa al video y agrega los conductores al video y al programa (sin quitar los
    que ya tenían). Un conductor que no está en el catálogo se crea: lo aprobó un humano."""
    if program is not None:
        video.program_id = program.id
    if not host_plan:
        return []
    target = program or db.get(Program, video.program_id)
    # Como venía en la propuesta (antes de mostrar el nombre oficial): permite deshacer uniones.
    index = host_index(db)
    suggestion = db.execute(
        select(StagingVideoSuggestion).where(
            StagingVideoSuggestion.video_id == video.id, StagingVideoSuggestion.status == "pending"
        )
    ).scalar_one_or_none()
    proposed = {}
    for original in (suggestion.host_names or []) if suggestion else []:
        found = index.get(host_key(original))
        if found is not None:
            proposed.setdefault(found.id, original)
    host_ids: list[int] = []
    for name, host in host_plan:
        if host is None:
            host = catalogs_service.create_item(db, Host, CatalogCreate(name=name))
        if host not in target.hosts:
            target.hosts.append(host)
        if all(link.host_id != host.id for link in video.host_links):
            original = proposed.get(host.id, name) if name == host.name else name
            video.host_links.append(VideoHost(host_id=host.id, extracted_name=original))
        if host.id not in host_ids:
            host_ids.append(host.id)
    return host_ids


def _close_suggestion(db: Session, video_id: int, accepted: bool) -> None:
    """Cierra la sugerencia pendiente del video: aceptada si el humano envió programa o
    conductores, rechazada si los dejó vacíos."""
    suggestion = db.execute(
        select(StagingVideoSuggestion).where(
            StagingVideoSuggestion.video_id == video_id, StagingVideoSuggestion.status == "pending"
        )
    ).scalar_one_or_none()
    if suggestion is not None:
        suggestion.status = "accepted" if accepted else "rejected"
        suggestion.reviewed_at = datetime.now(timezone.utc)


def _validated_contacts(db: Session, video_id: int, data: ReviewResolve, accept_ids: list[int]) -> None:
    """Valida los contactos ANTES de escribir: que sean pendientes de este video, que el tipo y la
    relación existan y que cada contacto aceptado apunte a un invitado que sí quedará registrado."""
    where = "app.services.staging_review._validated_contacts"
    accepted = [c.candidate_id for c in data.contacts]
    overlap = set(accepted) & set(data.reject_contact_ids)
    if (overlap or len(set(accepted)) != len(accepted)
            or len(set(data.reject_contact_ids)) != len(data.reject_contact_ids)):
        msg = f"Contactos repetidos o aceptados y rechazados a la vez: {sorted(overlap) or accepted}"
        logger.warning("[%s] %s", where, msg)
        raise ReviewInputError(msg)
    for candidate_id in [*accepted, *data.reject_contact_ids]:
        candidate = staging_service.get_contact_candidate(db, candidate_id)  # 404 si no existe
        if candidate.video_id != video_id:
            msg = f"El contacto {candidate_id} no pertenece al video {video_id}"
            logger.warning("[%s] %s", where, msg)
            raise ReviewInputError(msg)
        staging_service._ensure_pending(candidate, "contacto")  # 409 si ya se revisó
    added_names = {normalize_name(a.full_name) for a in data.added_guests}
    for item in data.contacts:
        _check_contact_references(db, item, f"El contacto {item.candidate_id}", accept_ids, added_names)
    for number, item in enumerate(data.added_contacts, start=1):
        _check_contact_references(db, item, f"El contacto agregado {number}", accept_ids, added_names)


def _check_contact_references(db: Session, item, label: str, accept_ids: list[int], added_names: set[str]) -> None:
    """Tipo, relación e invitado de un contacto (aceptado o agregado a mano) deben existir."""
    where = "app.services.staging_review._check_contact_references"
    contacts_service._check_contact_type(db, item.contact_type_id, current_id=None)
    if item.relationship_id is not None and db.get(ContactRelationship, item.relationship_id) is None:
        msg = f"La relación de contacto {item.relationship_id} no existe"
        logger.warning("[%s] %s", where, msg)
        raise InvalidReferenceError(msg)
    if item.guest_candidate_id is not None and item.guest_candidate_id not in accept_ids:
        msg = (f"{label} apunta al candidato de invitado {item.guest_candidate_id}, "
               "que no se acepta en esta resolución")
        logger.warning("[%s] %s", where, msg)
        raise ReviewInputError(msg)
    if item.added_guest_name is not None and normalize_name(item.added_guest_name) not in added_names:
        msg = f"{label} apunta a un invitado agregado que no existe en la resolución"
        logger.warning("[%s] %s", where, msg)
        raise ReviewInputError(msg)
    if item.existing_guest_id is not None:
        guests_service.get_guest(db, item.existing_guest_id)  # 404 si no existe


def _validated_categories(db: Session, data: ReviewResolve) -> None:
    """El talento que se asigna al aprobar debe existir y estar activo (se valida antes de escribir)."""
    where = "app.services.staging_review._validated_categories"
    by_key = None
    for item in data.guests:
        if item.category_id is not None:
            category = db.get(GuestCategory, item.category_id)
            if category is None or not category.is_active:
                msg = f"La categoría {item.category_id} no existe o está desactivada"
                logger.warning("[%s] %s", where, msg)
                raise InvalidReferenceError(msg)
        if item.new_category:
            if by_key is None:
                by_key = {normalize_name(c.name): c for c in db.execute(select(GuestCategory)).scalars()}
            existing = by_key.get(normalize_name(item.new_category))
            if existing is not None and not existing.is_active:
                msg = f"La categoría {existing.name!r} existe pero está desactivada; actívala primero"
                logger.warning("[%s] %s", where, msg)
                raise InvalidReferenceError(msg)


def _assign_category(db: Session, guest_id: int, item) -> None:
    """Agrega el talento elegido al invitado sin quitarle los que ya tiene."""
    if item.category_id is None and not item.new_category:
        return
    guest = guests_service.get_guest(db, guest_id)
    current = {c.id for c in guest.categories}
    guest.categories = guests_service._resolve_categories(
        db,
        [*current, *([item.category_id] if item.category_id is not None else [])],
        [item.new_category] if item.new_category else [],
        already_assigned=current,
    )
    db.commit()


def _guest_id_of(item, guest_by_candidate: dict[int, int], guest_by_added: dict[str, int]) -> int:
    if item.guest_candidate_id is not None:
        return guest_by_candidate[item.guest_candidate_id]
    if item.added_guest_name is not None:
        return guest_by_added[normalize_name(item.added_guest_name)]
    return item.existing_guest_id


MANUAL_CONTACT_EVIDENCE = "Visto en el video"


def _apply_added_contacts(
    db: Session, video_id: int, data: ReviewResolve,
    guest_by_candidate: dict[int, int], guest_by_added: dict[str, int],
) -> list[int]:
    """Crea los contactos que quien revisa capturó a mano: origen manual, con el video donde los
    vio. Si el invitado ya tenía ese contacto no se duplica: se devuelve el existente."""
    created: list[int] = []
    for item in data.added_contacts:
        guest_id = _guest_id_of(item, guest_by_candidate, guest_by_added)
        try:
            contact = contacts_service.create_contact(db, guest_id, ContactCreate(
                contact_type_id=item.contact_type_id, value=item.value, source="manual", verified=False,
            ))
        except ContactDuplicateError:
            created.append(db.execute(select(Contact.id).where(
                Contact.guest_id == guest_id, Contact.contact_type_id == item.contact_type_id,
                Contact.normalized_value == normalize_contact_value(item.value),
            )).scalar_one())
            logger.info(
                "[app.services.staging_review._apply_added_contacts] El invitado %s ya tenía ese "
                "contacto: no se duplica", guest_id,
            )
            continue
        contact.relationship_id = item.relationship_id
        contact.video_id = video_id
        contact.evidence = MANUAL_CONTACT_EVIDENCE
        db.commit()
        created.append(contact.id)
    return created


def _apply_contacts(
    db: Session, data: ReviewResolve, guest_by_candidate: dict[int, int], guest_by_added: dict[str, int],
) -> tuple[list[int], int]:
    """Crea los contactos aceptados y rechaza los descartados. Si el invitado ya tenía ese contacto,
    el candidato se cierra apuntando al existente (no se duplica ni se falla a medias)."""
    accepted_ids: list[int] = []
    for item in data.contacts:
        guest_id = _guest_id_of(item, guest_by_candidate, guest_by_added)
        accept = ContactCandidateAccept(
            guest_id=guest_id, contact_type_id=item.contact_type_id, value=item.value,
            relationship_id=item.relationship_id,
        )
        try:
            contact = staging_service.accept_contact_candidate(db, item.candidate_id, accept)
        except ContactDuplicateError:
            candidate = staging_service.get_contact_candidate(db, item.candidate_id)
            contact = db.execute(select(Contact).where(
                Contact.guest_id == guest_id, Contact.contact_type_id == item.contact_type_id,
                Contact.normalized_value == normalize_contact_value(item.value or candidate.value),
            )).scalar_one()
            candidate.status = "accepted"
            candidate.linked_contact_id = contact.id
            candidate.reviewed_at = datetime.now(timezone.utc)
            db.commit()
            logger.info(
                "[app.services.staging_review._apply_contacts] El invitado %s ya tenía el contacto "
                "del candidato %s: se vincula al existente", guest_id, item.candidate_id,
            )
        accepted_ids.append(contact.id)
    for candidate_id in data.reject_contact_ids:
        staging_service.reject_contact_candidate(db, candidate_id)
    return accepted_ids, len(data.reject_contact_ids)


def resolve_video(db: Session, video_id: int, data: ReviewResolve) -> dict:
    """Aplica la decisión del humano sobre un video. Valida todo ANTES de escribir.

    - `guests`: candidatos aceptados (con el nombre ya corregido); se vincula con el invitado
      existente de nombre idéntico, o se crea uno nuevo; se crea su participación en el video.
    - `reject_candidate_ids`: candidatos quitados.
    - `added_guests`: invitados que el humano agrega a mano.
    - `no_guests`: marca el video "sin invitados" y rechaza lo que quede pendiente.
    El estado del video queda `has_guests` si hubo al menos un invitado aceptado o agregado.
    """
    video = db.get(Video, video_id)
    if video is None:
        msg = f"No existe el video {video_id}"
        logger.warning("[app.services.staging_review.resolve_video] %s", msg)
        raise VideoNotFoundError(msg)

    accept_ids = [g.candidate_id for g in data.guests]
    overlap = set(accept_ids) & set(data.reject_candidate_ids)
    if overlap or len(set(accept_ids)) != len(accept_ids):
        msg = f"Candidatos repetidos o aceptados y rechazados a la vez: {sorted(overlap) or accept_ids}"
        logger.warning("[app.services.staging_review.resolve_video] %s", msg)
        raise ReviewInputError(msg)
    if data.no_guests and (data.guests or data.added_guests):
        msg = "No se puede marcar 'sin invitados' y a la vez aceptar o agregar invitados"
        logger.warning("[app.services.staging_review.resolve_video] %s", msg)
        raise ReviewInputError(msg)
    for candidate_id in [*accept_ids, *data.reject_candidate_ids]:
        _validated_pending(db, video_id, candidate_id)
    program, host_plan = _validated_program_and_hosts(db, video, data)
    _validated_contacts(db, video_id, data, accept_ids)
    _validated_categories(db, data)

    accepted_guest_ids: list[int] = []
    guest_by_candidate: dict[int, int] = {}
    guest_by_added: dict[str, int] = {}
    for item in data.guests:
        candidate = staging_service.get_guest_candidate(db, item.candidate_id)
        name = item.full_name or candidate.extracted_name
        existing_id = item.existing_guest_id
        if existing_id is None:
            match = _find_exact_guest(db, name)
            existing_id = match.id if match is not None else None
        if existing_id is not None:
            accept = GuestCandidateAccept(existing_guest_id=existing_id)
        else:
            accept = GuestCandidateAccept(full_name=name)
        guest_id = staging_service.accept_guest_candidate(db, item.candidate_id, accept).id
        _assign_category(db, guest_id, item)
        guest_by_candidate[item.candidate_id] = guest_id
        accepted_guest_ids.append(guest_id)

    rejected = 0
    for candidate_id in data.reject_candidate_ids:
        staging_service.reject_guest_candidate(db, candidate_id)
        rejected += 1

    for added in data.added_guests:
        if added.existing_guest_id is not None:
            guest = guests_service.get_guest(db, added.existing_guest_id)
        else:
            guest = _find_exact_guest(db, added.full_name) or guests_service.create_guest(
                db, GuestCreate(full_name=added.full_name)
            )
        _link_participation(db, guest.id, video_id)
        guest_by_added[normalize_name(added.full_name)] = guest.id
        accepted_guest_ids.append(guest.id)

    accepted_contact_ids, rejected_contacts = _apply_contacts(db, data, guest_by_candidate, guest_by_added)
    added_contact_ids = _apply_added_contacts(db, video_id, data, guest_by_candidate, guest_by_added)

    if data.no_guests:
        for candidate in db.execute(
            select(StagingGuestCandidate).where(
                StagingGuestCandidate.video_id == video_id, StagingGuestCandidate.status == "pending"
            )
        ).scalars().all():
            staging_service.reject_guest_candidate(db, candidate.id)
            rejected += 1
        video.guest_status = "no_guests"
    elif accepted_guest_ids:
        video.guest_status = "has_guests"

    host_ids = _apply_program_and_hosts(db, video, program, host_plan)
    _close_suggestion(db, video_id, accepted=data.program_id is not None or bool(data.host_names))
    db.commit()
    return {
        "video_id": video_id, "guest_status": video.guest_status,
        "accepted_guest_ids": accepted_guest_ids, "rejected_count": rejected,
        "program_id": video.program_id, "host_ids": host_ids,
        "accepted_contact_ids": accepted_contact_ids, "rejected_contact_count": rejected_contacts,
        "added_contact_ids": added_contact_ids,
    }
