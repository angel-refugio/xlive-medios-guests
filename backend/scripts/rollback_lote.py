"""Deshace un lote sin restaurar toda la BD: quita lo PENDIENTE de sus videos y respeta lo ya revisado.

Para una cohorte (`data/lotes/<nombre>.json` de `sync_videos`):
- borra los candidatos de invitado, los candidatos de contacto y las sugerencias de programa que sigan
  PENDIENTES (lo aceptado o rechazado por una persona no se toca, ni sus invitados, contactos y participaciones);
- si el video no tiene nada revisado, queda como recién traído (`last_ingested_at` vacío) para poder volver a
  analizarlo, y se desvinculan sus marcas de duplicado;
- con `--delete-videos` se BORRAN además los videos que quedaron sin ningún trabajo humano (sin participaciones,
  contactos, programa, tipo ni estado revisado).

Sin `--apply` solo muestra qué haría. No borra los archivos de lotes de la extracción (`data/pilot_*_db`): si
quieres volver a extraer, bórralos tú. Haz un respaldo de la BD antes de `--apply`.

Ejecutar desde backend/ (venv activo, `.env` cargado):
    python -m scripts.rollback_lote --name lote30                    # solo muestra
    python -m scripts.rollback_lote --name lote30 --apply
    python -m scripts.rollback_lote --name lote30 --apply --delete-videos
"""
import argparse
import logging
import sys
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db.session import make_engine, make_session_factory
from app.models.contact import Contact
from app.models.ingestion import StagingContactCandidate, StagingGuestCandidate, StagingVideoSuggestion
from app.models.participation import Participation
from app.models.video import Video, VideoHost
from scripts.sync_videos import LOTES_DIR, SyncError, cohort_path, load_cohort

logger = logging.getLogger(__name__)


@dataclass
class RollbackPlan:
    videos: int = 0
    missing: list[str] = field(default_factory=list)
    pending_guests: int = 0
    pending_contacts: int = 0
    pending_suggestions: int = 0
    videos_with_reviewed_work: list[int] = field(default_factory=list)
    reset_ids: list[int] = field(default_factory=list)       # sin nada revisado: vuelven a "recién traído"
    deletable_ids: list[int] = field(default_factory=list)   # sin ningún trabajo humano: se pueden borrar
    video_ids: list[int] = field(default_factory=list)


def _count(db: Session, model, video_ids: list[int], *conditions) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.video_id.in_(video_ids), *conditions)) or 0


def has_reviewed_work(db: Session, video: Video) -> bool:
    """Alguien ya decidió algo sobre el video: lo aceptó o rechazó, o le puso datos."""
    vid = video.id
    reviewed = (
        _count(db, StagingGuestCandidate, [vid], StagingGuestCandidate.status != "pending")
        + _count(db, StagingContactCandidate, [vid], StagingContactCandidate.status != "pending")
        + _count(db, StagingVideoSuggestion, [vid], StagingVideoSuggestion.status != "pending")
        + _count(db, Participation, [vid])
        + _count(db, VideoHost, [vid])
        + (db.scalar(select(func.count()).select_from(Contact).where(Contact.video_id == vid)) or 0)
    )
    return bool(
        reviewed or video.guest_status != "pending" or video.program_id or video.video_type_id
        or video.event_borough_id or video.part_of_video_id
    )


def build_plan(db: Session, youtube_ids: list[str]) -> RollbackPlan:
    videos = list(db.scalars(select(Video).where(Video.youtube_video_id.in_(youtube_ids)).order_by(Video.id)))
    plan = RollbackPlan(videos=len(videos), video_ids=[v.id for v in videos])
    plan.missing = [i for i in youtube_ids if i not in {v.youtube_video_id for v in videos}]
    if not videos:
        return plan
    ids = plan.video_ids
    plan.pending_guests = _count(db, StagingGuestCandidate, ids, StagingGuestCandidate.status == "pending")
    plan.pending_contacts = _count(db, StagingContactCandidate, ids, StagingContactCandidate.status == "pending")
    plan.pending_suggestions = _count(db, StagingVideoSuggestion, ids, StagingVideoSuggestion.status == "pending")
    for video in videos:
        if has_reviewed_work(db, video):
            plan.videos_with_reviewed_work.append(video.id)
        else:
            plan.reset_ids.append(video.id)
            plan.deletable_ids.append(video.id)
    return plan


def apply_plan(db: Session, plan: RollbackPlan, delete_videos: bool = False) -> None:
    """Aplica el plan en una sola transacción: si algo falla no queda nada a medias."""
    where = "scripts.rollback_lote.apply_plan"
    if not plan.video_ids:
        return
    try:
        db.execute(delete(StagingGuestCandidate).where(
            StagingGuestCandidate.video_id.in_(plan.video_ids), StagingGuestCandidate.status == "pending"))
        db.execute(delete(StagingContactCandidate).where(
            StagingContactCandidate.video_id.in_(plan.video_ids), StagingContactCandidate.status == "pending"))
        db.execute(delete(StagingVideoSuggestion).where(
            StagingVideoSuggestion.video_id.in_(plan.video_ids), StagingVideoSuggestion.status == "pending"))
        for video in db.scalars(select(Video).where(Video.id.in_(plan.reset_ids))):
            video.last_ingested_at = None
            video.possible_duplicate_of_video_id = None
        if delete_videos and plan.deletable_ids:
            db.execute(delete(Video).where(Video.id.in_(plan.deletable_ids)))
        db.commit()
    except Exception as exc:  # noqa: BLE001 - se deshace todo para no dejar el lote a medias
        db.rollback()
        msg = f"[{where}] No se pudo deshacer el lote: {exc}"
        logger.error(msg)
        raise SyncError(msg) from exc
    logger.info(
        "[%s] Lote deshecho: %d candidatos de invitado, %d de contacto y %d sugerencias pendientes; %d videos borrados",
        where, plan.pending_guests, plan.pending_contacts, plan.pending_suggestions,
        len(plan.deletable_ids) if delete_videos else 0,
    )


def describe(plan: RollbackPlan, delete_videos: bool) -> str:
    lines = [
        f"Videos del lote en la BD: {plan.videos}" + (f" (faltan {len(plan.missing)})" if plan.missing else ""),
        f"Se quitarían (solo lo PENDIENTE): {plan.pending_guests} candidatos de invitado, "
        f"{plan.pending_contacts} de contacto, {plan.pending_suggestions} sugerencias de programa",
        f"Videos con trabajo ya revisado (se respetan): {len(plan.videos_with_reviewed_work)}",
        f"Videos que vuelven a «recién traído»: {len(plan.reset_ids)}",
        f"Videos que se borrarían con --delete-videos: {len(plan.deletable_ids)}"
        + ("" if delete_videos else " (no se pidió)"),
    ]
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Deshace un lote: quita lo pendiente y respeta lo revisado.")
    p.add_argument("--name", help="Nombre del lote (data/lotes/<nombre>.json)")
    p.add_argument("--lotes-dir", type=Path, default=LOTES_DIR)
    p.add_argument("--apply", action="store_true", help="Aplicar (sin esto solo se muestra qué haría)")
    p.add_argument("--delete-videos", action="store_true", help="Borrar también los videos sin trabajo humano")
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    args = build_parser().parse_args(argv)
    if not args.name:
        print("ERROR: indica el lote con --name", file=sys.stderr)
        return 1
    if args.delete_videos and not args.apply:
        print("ERROR: --delete-videos solo se usa junto con --apply", file=sys.stderr)
        return 1
    try:
        cohort = load_cohort(cohort_path(args.name, args.lotes_dir))
        with make_session_factory(make_engine())() as db:
            plan = build_plan(db, cohort["youtube_ids"])
            print(describe(plan, args.delete_videos))
            if not args.apply:
                print("SIMULACIÓN: no se cambió nada. Usa --apply para aplicarlo (haz antes un respaldo de la BD).")
                return 0
            apply_plan(db, plan, args.delete_videos)
    except SyncError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print("Listo: el lote quedó deshecho (solo lo pendiente).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
