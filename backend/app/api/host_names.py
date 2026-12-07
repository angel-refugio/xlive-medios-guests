"""Endpoints de los otros nombres de los conductores y de su unión."""
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.db.session import get_db
from app.schemas.catalogs import CatalogOut
from app.services import host_names as service
from app.services.catalogs import CatalogDuplicateError

router = APIRouter(prefix="/host-aliases", tags=["host-aliases"], dependencies=[Depends(require_admin)])


class AliasCreate(BaseModel):
    host_id: int
    name: str = Field(max_length=150)


class AliasOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    host_id: int
    name: str


class HostMerge(BaseModel):
    source_id: int
    target_id: int


class AliasRemoved(BaseModel):
    # Conductor que volvió a quedar aparte, si había videos guardados con ese nombre.
    separated: CatalogOut | None


def _run(action):
    try:
        return action()
    except service.HostNameNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (service.HostNameError, CatalogDuplicateError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("", response_model=list[AliasOut])
def list_aliases(db: Session = Depends(get_db)):
    return service.list_aliases(db)


@router.post("", response_model=AliasOut, status_code=201)
def add_alias(data: AliasCreate, db: Session = Depends(get_db)):
    return _run(lambda: service.add_alias(db, data.host_id, data.name))


@router.post("/merge", response_model=CatalogOut)
def merge(data: HostMerge, db: Session = Depends(get_db)):
    return _run(lambda: service.merge(db, data.source_id, data.target_id))


@router.delete("/{alias_id}", response_model=AliasRemoved)
def remove_alias(alias_id: int, db: Session = Depends(get_db)):
    return AliasRemoved(separated=_run(lambda: service.remove_alias(db, alias_id)))
