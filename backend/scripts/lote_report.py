"""Reporte de un lote (cohorte) de la carga: qué propuso la IA y qué decidió quien revisó. Solo lectura.

Responde con números a las preguntas del plan del lote (`docs/LOTE_30_PLAN.md`): precisión de los invitados,
faltantes que se agregaron a mano, nombres corregidos, programa y conductores, contactos (ninguno inventado),
talento propuesto, y tokens y costo de la extracción. Separa los videos al azar (para estimar tasas) de los
casos difíciles elegidos a propósito (para ver que nada se rompe).

Con `--review-minutes` (el cronómetro de la revisión) calcula los minutos por video y lo que costaría revisar
todo el canal (`--total-videos`). Los valores de los contactos nunca se imprimen: solo conteos.

Ejecutar desde backend/ (venv activo, `.env` cargado):
    python -m scripts.lote_report --name lote30
    python -m scripts.lote_report --name lote30 --review-minutes 48 --out data/lotes/lote30_reporte.json
"""
import argparse
import json
import logging
import sys
from collections import Counter
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import make_engine, make_session_factory
from app.models.guest import Guest
from app.models.ingestion import StagingContactCandidate, StagingGuestCandidate, StagingVideoSuggestion
from app.models.participation import Participation
from app.models.video import Video
from scripts.sync_videos import LOTES_DIR, SyncError, cohort_path, load_cohort

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
DEFAULT_TOTAL_VIDEOS = 3500


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


def guest_metrics(db: Session, video_ids: list[int]) -> dict:
    candidates = list(db.scalars(select(StagingGuestCandidate).where(StagingGuestCandidate.video_id.in_(video_ids))))
    status = Counter(c.status for c in candidates)
    accepted, rejected = status["accepted"], status["rejected"]
    linked = {(c.video_id, c.linked_guest_id) for c in candidates if c.status == "accepted" and c.linked_guest_id}
    participations = db.execute(
        select(Participation.video_id, Participation.guest_id).where(Participation.video_id.in_(video_ids))
    ).all()
    added_by_hand = sum(1 for pair in participations if tuple(pair) not in linked)
    guests = {g.id: g for g in db.scalars(select(Guest).where(Guest.id.in_({gid for _, gid in linked})))} if linked else {}
    renamed = sum(
        1 for c in candidates
        if c.status == "accepted" and c.linked_guest_id in guests and guests[c.linked_guest_id].normalized_name != c.normalized_name
    )
    return {
        "candidatos": len(candidates), "pendientes": status["pending"], "aceptados": accepted, "rechazados": rejected,
        "precision": _ratio(accepted, accepted + rejected), "agregados_a_mano": added_by_hand,
        "cobertura": _ratio(accepted, accepted + added_by_hand), "nombres_corregidos": renamed,
    }


def suggestion_metrics(db: Session, video_ids: list[int]) -> dict:
    rows = list(db.scalars(select(StagingVideoSuggestion).where(StagingVideoSuggestion.video_id.in_(video_ids))))
    status = Counter(r.status for r in rows)
    return {
        "sugerencias": len(rows), "pendientes": status["pending"], "aceptadas": status["accepted"],
        "rechazadas": status["rejected"], "con_programa_del_catalogo": sum(1 for r in rows if r.program_name),
        "programas_nuevos_propuestos": sum(1 for r in rows if r.new_program_name),
    }


def contact_metrics(db: Session, video_ids: list[int]) -> dict:
    texts = {
        v.id: _squash(f"{v.title}\n{v.description or ''}")
        for v in db.scalars(select(Video).where(Video.id.in_(video_ids)))
    }
    rows = list(db.scalars(select(StagingContactCandidate).where(StagingContactCandidate.video_id.in_(video_ids))))
    status = Counter(r.status for r in rows)
    accepted = [r for r in rows if r.status == "accepted"]
    return {
        "candidatos": len(rows), "pendientes": status["pending"], "aceptados": len(accepted),
        "rechazados": status["rejected"], "dudosos": sum(1 for r in rows if r.doubtful),
        "sin_invitado": sum(1 for r in rows if r.guest_candidate_id is None),
        # Cada contacto sale de la regex sobre el texto: uno aceptado que no esté en el texto sería un invento.
        "aceptados_que_no_estan_en_el_texto": sum(
            1 for r in accepted if _squash(r.value) not in texts.get(r.video_id, "")
        ),
    }


def category_metrics(db: Session, video_ids: list[int]) -> dict:
    proposals = list(db.scalars(select(StagingGuestCandidate).where(
        StagingGuestCandidate.video_id.in_(video_ids), StagingGuestCandidate.category_match.is_not(None),
    )))
    ids = {c.linked_guest_id for c in proposals if c.status == "accepted" and c.linked_guest_id}
    guests = {g.id: g for g in db.scalars(select(Guest).where(Guest.id.in_(ids)))} if ids else {}
    kept = changed = unassigned = 0
    for c in proposals:
        if c.status != "accepted" or c.linked_guest_id not in guests:
            continue
        names = {cat.name for cat in guests[c.linked_guest_id].categories}
        if c.category_match in names:
            kept += 1
        elif names:
            changed += 1
        else:
            unassigned += 1
    reviewed = kept + changed + unassigned
    return {
        "propuestas": len(proposals), "nuevas_fuera_del_catalogo": sum(1 for c in proposals if c.category_is_new_suggestion),
        "con_evidencia": sum(1 for c in proposals if c.category_evidence),
        "pendientes": sum(1 for c in proposals if c.status == "pending"),
        "con_candidato_rechazado": sum(1 for c in proposals if c.status == "rejected"),
        "aceptadas_tal_cual": kept, "cambiadas_por_otro_talento": changed, "sin_asignar_al_aprobar": unassigned,
        "tasa_aceptadas": _ratio(kept, reviewed),
    }


def group_metrics(db: Session, video_ids: list[int]) -> dict:
    statuses = Counter(db.scalars(select(Video.guest_status).where(Video.id.in_(video_ids))))
    return {
        "videos": len(video_ids), "estado_de_los_videos": dict(statuses),
        "invitados": guest_metrics(db, video_ids), "programa_y_conductores": suggestion_metrics(db, video_ids),
        "contactos": contact_metrics(db, video_ids), "talento": category_metrics(db, video_ids),
    }


def usage_summary(pilot_dir: Path | None) -> dict | None:
    """Tokens y costo de la extracción, de los lotes guardados por `run_claude_pilot` (si existen)."""
    if pilot_dir is None or not Path(pilot_dir).exists():
        return None
    from scripts.run_claude_pilot import load_results
    _, _, total = load_results(Path(pilot_dir))
    return {
        "llamadas": total.calls, "tokens_entrada": total.total_input_tokens, "tokens_salida": total.output_tokens,
        "costo_de_referencia_usd": round(total.reported_cost_usd, 4),
    }


def build_report(db: Session, cohort: dict, pilot_dir: Path | None = None, review_minutes: float | None = None,
                 total_videos: int = DEFAULT_TOTAL_VIDEOS) -> dict:
    ids = cohort["youtube_ids"]
    videos = {v.youtube_video_id: v.id for v in db.scalars(select(Video).where(Video.youtube_video_id.in_(ids)))}
    present = [videos[i] for i in ids if i in videos]
    report = {
        "lote": cohort.get("name"), "videos_en_la_cohorte": len(ids), "videos_en_la_bd": len(present),
        "videos_que_faltan": [i for i in ids if i not in videos], "todos": group_metrics(db, present),
    }
    if "edge" in cohort:
        edge_ids = [videos[i] for i in cohort["edge"] if i in videos]
        random_ids = [videos[i] for i in cohort.get("random", []) if i in videos]
        report["al_azar"] = group_metrics(db, random_ids)
        report["casos_dificiles"] = group_metrics(db, edge_ids)
        report["casos_dificiles"]["clases"] = dict(Counter(cohort["edge"].values()))
    report["extraccion"] = usage_summary(pilot_dir)
    if review_minutes is not None and present:
        per_video = review_minutes / len(present)
        report["revision"] = {
            "minutos_totales": review_minutes, "minutos_por_video": round(per_video, 2),
            "horas_estimadas_para_el_canal": round(per_video * total_videos / 60, 1), "videos_del_canal": total_videos,
        }
    return report


def _pct(value: float | None) -> str:
    return "sin datos" if value is None else f"{value * 100:.1f} %"


def format_report(report: dict) -> str:
    def block(title: str, g: dict) -> list[str]:
        gu, pr, co, ta = g["invitados"], g["programa_y_conductores"], g["contactos"], g["talento"]
        return [
            f"== {title}: {g['videos']} videos · estado: {g['estado_de_los_videos']}",
            f"Invitados: {gu['candidatos']} candidatos · aceptados {gu['aceptados']} · rechazados {gu['rechazados']} · "
            f"pendientes {gu['pendientes']} · precisión {_pct(gu['precision'])} · agregados a mano {gu['agregados_a_mano']} · "
            f"cobertura {_pct(gu['cobertura'])} · nombres corregidos {gu['nombres_corregidos']}",
            f"Programa y conductores: {pr['sugerencias']} sugerencias · aceptadas {pr['aceptadas']} · rechazadas "
            f"{pr['rechazadas']} · con programa del catálogo {pr['con_programa_del_catalogo']} · programas nuevos "
            f"{pr['programas_nuevos_propuestos']}",
            f"Contactos: {co['candidatos']} candidatos · aceptados {co['aceptados']} · rechazados {co['rechazados']} · "
            f"dudosos {co['dudosos']} · sin invitado {co['sin_invitado']} · aceptados que NO están en el texto "
            f"{co['aceptados_que_no_estan_en_el_texto']}",
            f"Talento: {ta['propuestas']} propuestas ({ta['nuevas_fuera_del_catalogo']} fuera del catálogo, "
            f"{ta['con_evidencia']} con evidencia) · aceptadas tal cual {ta['aceptadas_tal_cual']} · cambiadas "
            f"{ta['cambiadas_por_otro_talento']} · sin asignar {ta['sin_asignar_al_aprobar']} · tasa {_pct(ta['tasa_aceptadas'])}",
        ]

    lines = [
        f"Lote {report['lote']}: {report['videos_en_la_bd']} de {report['videos_en_la_cohorte']} videos en la BD",
    ]
    if report["videos_que_faltan"]:
        lines.append(f"AVISO: {len(report['videos_que_faltan'])} video(s) de la cohorte no están en la BD")
    lines += block("Todos", report["todos"])
    for key, title in (("al_azar", "Al azar"), ("casos_dificiles", "Casos difíciles")):
        if key in report:
            lines += block(title, report[key])
    if report.get("casos_dificiles", {}).get("clases"):
        lines.append(f"Clases de caso difícil: {report['casos_dificiles']['clases']}")
    ex = report.get("extraccion")
    lines.append(
        "Extracción: " + (
            f"{ex['llamadas']} llamadas · entrada {ex['tokens_entrada']:,} · salida {ex['tokens_salida']:,} tokens · "
            f"costo de referencia {ex['costo_de_referencia_usd']} USD" if ex else "sin lotes guardados (usa --pilot-dir)"
        )
    )
    rev = report.get("revision")
    lines.append(
        "Revisión: " + (
            f"{rev['minutos_por_video']} min por video → unas {rev['horas_estimadas_para_el_canal']} h para "
            f"{rev['videos_del_canal']:,} videos" if rev else "falta el cronómetro (--review-minutes)"
        )
    )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Reporte de un lote de la carga (solo lectura).")
    p.add_argument("--name", help="Nombre del lote (data/lotes/<nombre>.json)")
    p.add_argument("--cohort", type=Path, help="Ruta de la cohorte (en vez de --name)")
    p.add_argument("--lotes-dir", type=Path, default=LOTES_DIR)
    p.add_argument("--pilot-dir", type=Path, default=None, help="Carpeta de lotes de la extracción (tokens y costo)")
    p.add_argument("--review-minutes", type=float, default=None, help="Minutos que tomó revisar el lote")
    p.add_argument("--total-videos", type=int, default=DEFAULT_TOTAL_VIDEOS)
    p.add_argument("--out", type=Path, default=None, help="Guardar el reporte en JSON")
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    args = build_parser().parse_args(argv)
    if bool(args.name) == bool(args.cohort):
        print("ERROR: indica el lote con --name o con --cohort (solo uno)", file=sys.stderr)
        return 1
    if args.review_minutes is not None and args.review_minutes <= 0:
        print("ERROR: --review-minutes debe ser mayor que 0", file=sys.stderr)
        return 1
    try:
        cohort = load_cohort(args.cohort or cohort_path(args.name, args.lotes_dir))
        with make_session_factory(make_engine())() as db:
            report = build_report(db, cohort, args.pilot_dir, args.review_minutes, args.total_videos)
    except SyncError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(format_report(report))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"Reporte guardado en {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
