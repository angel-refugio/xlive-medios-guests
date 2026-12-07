"""Exportación a CSV y PDF (Fase 5). Pide la contraseña del admin en CADA exportación."""
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.api.deps import require_admin
from app.core.security import verify_password
from app.db.session import get_db
from app.models.user import User
from app.schemas.export import ExportRequest
from app.services import export as service
from app.services.search import SearchInputError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/export", tags=["export"])

_FILE_NAMES = {"guests": "invitados", "videos": "videos", "hosts": "conductor"}


@router.post("/search")
def export_search(
    data: ExportRequest, user: User = Depends(require_admin), db: Session = Depends(get_db)
) -> Response:
    """Exporta lo que devuelve el buscador con los mismos filtros. La contraseña se valida aquí, en el
    backend; si es incorrecta responde 403 (no 401: el cliente cerraría la sesión). Nunca se escribe la
    contraseña ni los valores de contactos en el registro."""
    if not verify_password(data.password, user.password_hash):
        logger.warning("[app.api.export.export_search] Contraseña incorrecta al exportar (usuario %r)", user.username)
        raise HTTPException(status_code=403, detail="Contraseña incorrecta")

    filters = data.filters.model_dump()
    try:
        content, media_type, rows = service.export_file(db, data.view, data.format, filters)
    except (service.ExportError, SearchInputError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    logger.info(
        "[app.api.export.export_search] %r exportó %s en %s (%d filas, alcance %s)",
        user.username, data.view, data.format, rows, filters["scope"],
    )
    filename = f"xlive_{_FILE_NAMES[data.view]}_{datetime.now():%Y%m%d}.{data.format}"
    return Response(
        content=content, media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
