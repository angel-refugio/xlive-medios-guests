"""Búsqueda por conductor. Solo lectura.

- `reviewed`: una persona guardó el conductor en el video (`video_hosts`).
- `unreviewed`: la ingesta lo propone y nadie ha revisado el video (sugerencia `pending`; se
  reconocen sus otros nombres). Los nombres "dudosos" no cuentan.
- `both`: las dos cosas. Las copias de videos duplicados (📱) no aparecen.
"""
import logging
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.catalogs import Host
from app.models.ingestion import StagingVideoSuggestion
from app.models.video import Video, VideoHost
from app.services.catalogs import host_key
from app.services.host_names import host_index
from app.services.search import (
    DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE, SCOPES, SearchInputError, _not_copy_clause, _video_conditions,
)
from app.services.search_videos import _build_results

logger = logging.getLogger(__name__)


def list_hosts(db: Session) -> list[dict]:
    """Conductores que aparecen en videos revisados, con su número de videos."""
    rows = db.execute(
        select(Host.id, Host.name, func.count(VideoHost.video_id))
        .join(VideoHost, VideoHost.host_id == Host.id)
        .join(Video, Video.id == VideoHost.video_id)
        .where(_not_copy_clause(db))
        .group_by(Host.id, Host.name)
        .order_by(func.lower(Host.name))
    )
    return [{"id": i, "name": name, "reviewed_videos": count} for i, name, count in rows]


def search_by_host(
    db: Session,
    *,
    host_id: int,
    scope: str = "reviewed",
    program_ids: list[int] | None = None,
    published_from: date | None = None,
    published_to: date | None = None,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
) -> tuple[list[dict], int]:
    """Videos del conductor: revisados primero y, en cada grupo, del más reciente al más antiguo. Devuelve (página, total). El programa
    es el asignado al video; uno sin revisar todavía no lo tiene y queda fuera al filtrar."""
    where = "app.services.search_hosts.search_by_host"
    if scope not in SCOPES:
        msg = f"Alcance desconocido: {scope!r} (usa {', '.join(SCOPES)})"
        logger.warning("[%s] %s", where, msg)
        raise SearchInputError(msg)
    if published_from and published_to and published_from > published_to:
        msg = f"El rango de fechas está al revés: {published_from} > {published_to}"
        logger.warning("[%s] %s", where, msg)
        raise SearchInputError(msg)
    if db.get(Host, host_id) is None:
        msg = f"No existe el conductor {host_id}"
        logger.warning("[%s] %s", where, msg)
        raise SearchInputError(msg)

    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    reviewed = set(db.scalars(select(VideoHost.video_id).where(VideoHost.host_id == host_id)))
    proposed: set[int] = set()
    if scope != "reviewed":
        index = host_index(db)
        keys = {key for key, host in index.items() if host.id == host_id}
        for video_id, names in db.execute(
            select(StagingVideoSuggestion.video_id, StagingVideoSuggestion.host_names)
            .where(StagingVideoSuggestion.status == "pending")
        ):
            if video_id not in reviewed and any(host_key(n) in keys for n in names or []):
                proposed.add(video_id)

    ids = proposed if scope == "unreviewed" else reviewed | proposed
    filters = [
        Video.id.in_(ids),
        _not_copy_clause(db),
        *_video_conditions(program_ids, None, None, None, published_from, published_to),
    ]
    total = db.execute(select(func.count(Video.id)).where(*filters)).scalar_one()
    videos = list(db.scalars(
        select(Video).where(*filters)
        # Primero los revisados; cada grupo del más reciente al más antiguo.
        .order_by(
            Video.id.in_(reviewed).desc(),
            Video.published_at.is_(None), Video.published_at.desc(), Video.id.desc(),
        )
        .limit(page_size).offset((page - 1) * page_size)
    ))
    # En un video revisado salen sus invitados confirmados; en uno sin revisar, también los propuestos.
    items = {}
    for is_reviewed, guest_scope in ((True, "reviewed"), (False, "both")):
        group = [v for v in videos if (v.id in reviewed) is is_reviewed]
        for item in _build_results(db, group, guest_scope):
            items[item["id"]] = {**item, "host_reviewed": is_reviewed}
    return [items[v.id] for v in videos], total
