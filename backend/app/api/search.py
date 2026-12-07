"""Endpoint de búsqueda de invitados (Fase 4). Solo lectura, protegido con require_admin."""
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.db.session import get_db
from app.schemas.guests import MAX_AGE
from app.schemas.search import SearchGuestPage, SearchHostOption, SearchHostPage, SearchVideoPage
from app.services import search as service
from app.services import search_hosts as hosts_service
from app.services import search_videos as videos_service

router = APIRouter(prefix="/search", tags=["search"], dependencies=[Depends(require_admin)])


@router.get("/guests", response_model=SearchGuestPage)
def search_guests(
    scope: Literal["reviewed", "unreviewed", "both"] = "reviewed",
    q: str | None = Query(None, max_length=200),
    category_ids: list[int] | None = Query(None),
    program_ids: list[int] | None = Query(None),
    has_contacts: bool | None = None,
    contact_type_ids: list[int] | None = Query(None),
    published_from: date | None = None,
    published_to: date | None = None,
    # Soportados por la API aunque la pantalla de la primera versión no los muestra.
    age_min: int | None = Query(None, ge=0, le=MAX_AGE),
    age_max: int | None = Query(None, ge=0, le=MAX_AGE),
    borough_id: int | None = None,
    event_borough_ids: list[int] | None = Query(None),
    video_type_ids: list[int] | None = Query(None),
    video_id: int | None = None,
    # Re-contacto (Fase 6): invitados que llevan este tiempo o más sin salir.
    not_seen_months: int | None = Query(None, ge=1, le=600),
    # Fichas por completar: les falta al menos uno de estos datos.
    missing: list[Literal["category", "age", "borough", "contact"]] | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(service.DEFAULT_PAGE_SIZE, ge=1, le=service.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
):
    try:
        items, total = service.search_guests(
            db, scope=scope, q=q, category_ids=category_ids, program_ids=program_ids,
            has_contacts=has_contacts, contact_type_ids=contact_type_ids,
            published_from=published_from, published_to=published_to,
            age_min=age_min, age_max=age_max, borough_id=borough_id,
            event_borough_ids=event_borough_ids, video_type_ids=video_type_ids, video_id=video_id,
            not_seen_months=not_seen_months, missing=missing, page=page, page_size=page_size,
        )
    except service.SearchInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return SearchGuestPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/hosts", response_model=list[SearchHostOption])
def list_hosts(db: Session = Depends(get_db)):
    return hosts_service.list_hosts(db)


@router.get("/by-host", response_model=SearchHostPage)
def search_by_host(
    host_id: int,
    scope: Literal["reviewed", "unreviewed", "both"] = "reviewed",
    program_ids: list[int] | None = Query(None),
    published_from: date | None = None,
    published_to: date | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(service.DEFAULT_PAGE_SIZE, ge=1, le=service.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
):
    try:
        items, total = hosts_service.search_by_host(
            db, host_id=host_id, scope=scope, program_ids=program_ids,
            published_from=published_from, published_to=published_to, page=page, page_size=page_size,
        )
    except service.SearchInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return SearchHostPage(items=items, total=total, page=page, page_size=page_size)


@router.get("/videos", response_model=SearchVideoPage)
def search_videos(
    scope: Literal["reviewed", "unreviewed", "both"] = "reviewed",
    q: str | None = Query(None, max_length=200),
    category_ids: list[int] | None = Query(None),
    program_ids: list[int] | None = Query(None),
    has_contacts: bool | None = None,
    contact_type_ids: list[int] | None = Query(None),
    published_from: date | None = None,
    published_to: date | None = None,
    # Soportados por la API aunque la pantalla de la primera versión no los muestra.
    event_borough_ids: list[int] | None = Query(None),
    video_type_ids: list[int] | None = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(service.DEFAULT_PAGE_SIZE, ge=1, le=service.MAX_PAGE_SIZE),
    db: Session = Depends(get_db),
):
    try:
        items, total = videos_service.search_videos(
            db, scope=scope, q=q, category_ids=category_ids, program_ids=program_ids,
            has_contacts=has_contacts, contact_type_ids=contact_type_ids,
            published_from=published_from, published_to=published_to,
            event_borough_ids=event_borough_ids, video_type_ids=video_type_ids,
            page=page, page_size=page_size,
        )
    except service.SearchInputError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return SearchVideoPage(items=items, total=total, page=page, page_size=page_size)
