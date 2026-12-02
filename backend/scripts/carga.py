"""Orden única de la carga: encadena todo el camino YouTube → BD → Claude Code → Staging Review, paso a paso.

Es el ensayo y también la carga masiva: el lote de 30 y los ~3,500 videos usan la MISMA orden, solo cambia el
número. Se detiene en el primer paso que falla y dice cómo seguir (`--from-step`). Cada paso reutiliza el script
que ya existe y tiene sus propias pruebas:

    backup      respaldo de la BD con pg_dump (docker exec)            → data/backups/pre_<lote>_<fecha>.sql
    sync        trae los videos nuevos del canal, sin analizarlos       → scripts.sync_videos
    extract     extrae con Claude Code (instrucciones y catálogos)       → scripts.run_claude_pilot
    import_dry  simula la importación a Staging Review                  → scripts.import_claude_results --dry-run
    import      importa los candidatos (pide confirmación)              → scripts.import_claude_results
    duplicates  empareja los pares con 📱 de lo recién analizado         → scripts.reconcile_duplicates --yes
    report      reporte del lote (calidad, tokens, tiempo de revisión)   → scripts.lote_report

Todo se guarda como CANDIDATO: nada pasa a las tablas finales sin revisión humana. La extracción consume la
cuota de tu suscripción de Claude Code, así que corre `extract` con `--limit` chico la primera vez.

Ejecutar desde backend/ (venv activo, `.env` cargado, Docker arriba):
    python -m scripts.carga --name lote30 --count 30 --seed 7
    python -m scripts.carga --name lote30 --count 30 --only extract --limit 5        # prueba corta
    python -m scripts.carga --name lote30 --from-step extract                        # retomar tras un fallo
    python -m scripts.carga --name lote30 --only report --review-minutes 48
    python -m scripts.carga --name carga --mode all --yes                            # carga masiva
    python -m scripts.carga --name 2022_1 --mode all --since 2022-01-01 --until 2022-07-01 --yes   # un semestre
"""
import argparse
import json
import logging
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from scripts import import_claude_results, lote_report, reconcile_duplicates, run_claude_pilot, sync_videos
from scripts.sync_videos import LOTES_DIR, cohort_path

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
BACKUPS_DIR = DATA_DIR / "backups"
STEPS = ("backup", "sync", "extract", "import_dry", "import", "duplicates", "report")
DEFAULT_CONTAINER = "proyectoxlivemedios-db-1"
DEFAULT_INSTRUCTIONS = "v6"


class CargaError(RuntimeError):
    """Falla de la orden de carga; el mensaje indica módulo y función."""


def _fail(function: str, message: str) -> CargaError:
    full = f"[scripts.carga.{function}] {message}"
    logger.error(full)
    return CargaError(full)


def backup_database(container: str, name: str, backups_dir: Path = BACKUPS_DIR, runner=subprocess.run) -> Path:
    """Respalda la BD con `pg_dump` dentro del contenedor. Si el archivo sale vacío o incompleto, lo borra y falla."""
    if shutil.which("docker") is None:
        raise _fail("backup_database", "No se encontró docker en el PATH (usa --skip-backup si ya hiciste el respaldo)")
    backups_dir.mkdir(parents=True, exist_ok=True)
    path = backups_dir / f"pre_{name}_{datetime.now():%Y%m%d_%H%M%S}.sql"
    with path.open("wb") as out:
        result = runner(
            ["docker", "exec", container, "sh", "-c", 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"'],
            stdout=out, stderr=subprocess.PIPE,
        )
    content_ok = path.exists() and path.stat().st_size > 0 and b"CREATE TABLE" in path.read_bytes()[:2_000_000]
    if result.returncode != 0 or not content_ok:
        path.unlink(missing_ok=True)
        detail = (result.stderr or b"").decode("utf-8", "replace").strip()[:300]
        raise _fail("backup_database", f"El respaldo falló (contenedor {container!r}): {detail or 'archivo vacío o incompleto'}")
    return path


def pilot_dir(instructions: str) -> Path:
    return run_claude_pilot.default_out_dir(instructions, True)


def step_commands(args: argparse.Namespace) -> dict[str, list[str] | None]:
    """Argumentos de cada paso que es un script (el respaldo es una función propia)."""
    cohort = str(cohort_path(args.name, args.lotes_dir))
    sync = ["--name", args.name, "--mode", args.mode, "--count", str(args.count), "--edge", str(args.edge),
            "--lotes-dir", str(args.lotes_dir)]
    if args.seed is not None:
        sync += ["--seed", str(args.seed)]
    for option in ("since", "until"):
        if getattr(args, option, None):
            sync += [f"--{option}", getattr(args, option)]
    if args.force:
        sync.append("--force")
    extract = ["--from-db", "--with-catalog", "--instructions", args.instructions, "--cohort", cohort,
               "--model", args.model]
    if args.limit:
        extract += ["--limit", str(args.limit)]
    report = ["--name", args.name, "--lotes-dir", str(args.lotes_dir), "--pilot-dir", str(pilot_dir(args.instructions)),
              "--out", str(args.lotes_dir / f"{args.name}_reporte.json")]
    if args.review_minutes is not None:
        report += ["--review-minutes", str(args.review_minutes)]
    return {
        "backup": None, "sync": sync, "extract": extract,
        "import_dry": [str(pilot_dir(args.instructions)), "--cohort", cohort, "--dry-run"],
        "import": [str(pilot_dir(args.instructions)), "--cohort", cohort],
        "duplicates": ["--yes"], "report": report,
    }


def select_steps(only: str | None, from_step: str | None, skip_backup: bool) -> list[str]:
    if only:
        return [only]
    steps = list(STEPS)
    if from_step:
        steps = steps[steps.index(from_step):]
    return [s for s in steps if not (s == "backup" and skip_backup)]


def preflight(steps: list[str]) -> None:
    """Revisa lo imprescindible ANTES de empezar, para no fallar a la mitad por algo que se veía venir."""
    if "extract" in steps and shutil.which("claude") is None:
        raise _fail("preflight", "No se encontró `claude` (Claude Code) en el PATH: instálalo o inicia sesión")
    if "backup" in steps and shutil.which("docker") is None:
        raise _fail("preflight", "No se encontró docker en el PATH (usa --skip-backup si ya hiciste el respaldo)")


def run_step(step: str, args: argparse.Namespace, commands: dict) -> int:
    if step == "backup":
        path = backup_database(args.container, args.name, args.backups_dir)
        print(f"Respaldo listo: {path} ({path.stat().st_size / 1024:,.0f} KB)")
        return 0
    argv = commands[step]
    if step == "import" and not args.yes:
        answer = input("¿Importar los candidatos a Staging Review? Revisa antes la simulación. [s/N] ").strip().lower()
        if answer not in ("s", "si", "sí", "y", "yes"):
            print("Importación cancelada; nada se guardó. Retoma con --from-step import.")
            return 2
    modules = {
        "sync": sync_videos, "extract": run_claude_pilot, "import_dry": import_claude_results,
        "import": import_claude_results, "duplicates": reconcile_duplicates, "report": lote_report,
    }
    return modules[step].main(argv)


def run(args: argparse.Namespace) -> int:
    steps = select_steps(args.only, args.from_step, args.skip_backup)
    try:
        preflight(steps)
    except CargaError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    commands = step_commands(args)
    log = {"lote": args.name, "inicio": datetime.now(timezone.utc).isoformat(), "pasos": []}
    log_path = args.lotes_dir / f"{args.name}_carga.json"
    print(f"Lote {args.name!r}: {' → '.join(steps)}")
    code = 0
    for step in steps:
        print(f"\n=== Paso «{step}» ===")
        started = time.monotonic()
        try:
            code = run_step(step, args, commands)
        except CargaError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            code = 1
        except (sync_videos.SyncError, SystemExit) as exc:   # los scripts reportan sus errores con código de salida
            print(f"ERROR en {step}: {exc}", file=sys.stderr)
            code = 1
        seconds = round(time.monotonic() - started, 1)
        log["pasos"].append({"paso": step, "codigo": code, "segundos": seconds})
        if code != 0:
            print(
                f"\nEl paso «{step}» no terminó bien (código {code}). Corrige y retoma con: "
                f"python -m scripts.carga --name {args.name} --from-step {step}", file=sys.stderr,
            )
            break
        print(f"Paso «{step}» listo en {seconds:,.1f} s.")
    log["fin"] = datetime.now(timezone.utc).isoformat()
    log["resultado"] = "completo" if code == 0 else "detenido"
    args.lotes_dir.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1), encoding="utf-8")
    if code == 0:
        print(f"\nTodo listo. Bitácora con los tiempos: {log_path}")
    return code


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Orden única de la carga (lote de prueba y carga masiva).")
    p.add_argument("--name", required=True, help="Nombre del lote (data/lotes/<nombre>.json)")
    p.add_argument("--mode", choices=sync_videos.MODES, default="mixed", help="Cómo elegir los videos nuevos")
    p.add_argument("--count", type=int, default=30)
    p.add_argument("--edge", type=int, default=6, help="Casos difíciles a propósito (modo mixed)")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--since", default=None, help="Solo videos desde esta fecha (AAAA-MM-DD, incluida)")
    p.add_argument("--until", default=None, help="Solo videos antes de esta fecha (AAAA-MM-DD, no incluida)")
    p.add_argument("--force", action="store_true", help="Sobrescribir la cohorte si el lote ya existe")
    p.add_argument("--instructions", choices=run_claude_pilot.claude_extraction.INSTRUCTIONS_VERSIONS,
                   default=DEFAULT_INSTRUCTIONS)
    p.add_argument("--model", default=run_claude_pilot.DEFAULT_MODEL)
    p.add_argument("--limit", type=int, default=None, help="Extraer solo los primeros N (prueba corta)")
    p.add_argument("--only", choices=STEPS, help="Correr un solo paso")
    p.add_argument("--from-step", choices=STEPS, help="Empezar desde este paso (para retomar tras un fallo)")
    p.add_argument("--skip-backup", action="store_true", help="No hacer el respaldo (ya lo hiciste tú)")
    p.add_argument("--yes", action="store_true", help="No pedir confirmación antes de importar")
    p.add_argument("--review-minutes", type=float, default=None, help="Minutos de revisión (paso report)")
    p.add_argument("--container", default=DEFAULT_CONTAINER, help="Contenedor de Docker con PostgreSQL")
    p.add_argument("--lotes-dir", type=Path, default=LOTES_DIR)
    p.add_argument("--backups-dir", type=Path, default=BACKUPS_DIR)
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    args = build_parser().parse_args(argv)
    if args.only and args.from_step:
        print("ERROR: usa --only o --from-step, no los dos", file=sys.stderr)
        return 1
    if args.limit is not None and args.limit < 1:
        print("ERROR: --limit debe ser al menos 1", file=sys.stderr)
        return 1
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
