"""Rellena `video_hosts` en los videos revisados antes de que existiera la tabla.

Solo AGREGA filas en `video_hosts`; no cambia invitados, participaciones, programas ni sugerencias.
Toma los videos cuya sugerencia fue ACEPTADA y agrega los conductores propuestos que estén en el
catálogo y ligados al programa del video (señal de que alguien los aprobó). Los videos que quedan sin
conductor se listan para revisarlos a mano desde la edición del video.

Ejecutar desde backend/ (con respaldo previo):
    python -m scripts.backfill_video_hosts            # simulación
    python -m scripts.backfill_video_hosts --apply
"""
import argparse
import logging
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import make_engine, make_session_factory
from app.models.ingestion import StagingVideoSuggestion
from app.models.video import Video, VideoHost
from app.services.catalogs import normalize_name

logger = logging.getLogger(__name__)


def backfill(db: Session, apply: bool = False) -> tuple[list[tuple[Video, list[str]]], list[Video]]:
    """Devuelve (videos con los conductores a agregar, videos revisados que quedan sin conductor)."""
    added: list[tuple[Video, list[str]]] = []
    without: list[Video] = []
    suggestions = db.scalars(
        select(StagingVideoSuggestion)
        .where(StagingVideoSuggestion.status == "accepted")
        .order_by(StagingVideoSuggestion.video_id)
    ).all()
    for suggestion in suggestions:
        video = suggestion.video
        if video.host_links:  # ya tiene: se respeta lo guardado
            continue
        program_hosts = {normalize_name(h.name): h for h in video.program.hosts} if video.program else {}
        found = {}
        for name in suggestion.host_names or []:
            host = program_hosts.get(normalize_name(name))
            if host is not None:
                found.setdefault(host.id, (host, name))
        if not found:
            without.append(video)
            continue
        added.append((video, [host.name for host, _ in found.values()]))
        if apply:
            video.host_links = [VideoHost(host_id=i, extracted_name=name) for i, (_, name) in found.items()]
    if apply:
        db.commit()
    return added, without


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Rellena los conductores de los videos ya revisados")
    parser.add_argument("--apply", action="store_true", help="Guardar (sin esto solo simula)")
    args = parser.parse_args(argv)
    try:
        with make_session_factory(make_engine())() as db:
            added, without = backfill(db, apply=args.apply)
            print("APLICADO" if args.apply else "SIMULACIÓN (no se guardó nada)")
            for video, names in added:
                print(f"  + video {video.id}: {', '.join(names)} | {video.title}")
            for video in without:
                print(f"  ? video {video.id} sin conductor | {video.title}")
            print(f"Con conductor: {len(added)} | revisados sin conductor: {len(without)}")
    except Exception:
        logger.exception("[scripts.backfill_video_hosts.main] Falló el relleno de conductores")
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO)
    raise SystemExit(main())
