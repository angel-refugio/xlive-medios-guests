"""Trae videos NUEVOS del canal a la BD, sin analizarlos: el primer paso del lote de prueba y de la carga masiva.

Usa las mismas funciones que la ingesta (`youtube_client` + `ingestion.upsert_video`), pero no corre ningún
modelo: los videos quedan con `last_ingested_at` vacío, listos para `run_claude_pilot --only-new`. Un video que
ya está en la BD (de cualquier origen) nunca se vuelve a traer. Es seguro repetirlo.

Cada corrida guarda su COHORTE en `data/lotes/<nombre>.json` (los ids de YouTube y por qué se eligieron), que
usan `run_claude_pilot --cohort`, `lote_report` y `rollback_lote` para hablar solo de esos videos.

Modos (`--mode`):
- `mixed` (por defecto): `--count` videos con la mayoría al azar (para estimar tasas sin sesgo) y hasta
  `--edge` casos difíciles a propósito (sin descripción, con contactos, duplicado 📱, corto, de antes de 2022).
- `random`: todos al azar.   - `newest`: los más recientes.   - `all`: todos los nuevos del canal (carga masiva).

Periodo (`--since` / `--until`, fechas AAAA-MM-DD; `--until` NO se incluye): limita la carga a los videos publicados
en ese rango, para cargar por tandas (2022-1, 2022-2…) y dejar 2020–2021 para después si se necesitan.

Ejecutar desde backend/ (venv activo, `.env` con YOUTUBE_API_KEY):
    python -m scripts.sync_videos --name 2022_1 --mode all --since 2022-01-01 --until 2022-07-01
    python -m scripts.sync_videos --name lote30 --count 30 --seed 7
    python -m scripts.sync_videos --name lote30 --count 30 --dry-run      # elige y muestra, no guarda
    python -m scripts.sync_videos --name carga --mode all                 # carga masiva
Los contactos de los videos no se imprimen: solo conteos.
"""
import argparse
import json
import logging
import random
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_youtube_api_key
from app.db.session import make_engine, make_session_factory
from app.models.video import Video
from app.services import contact_candidates, contact_filters, ingestion, youtube_client
from app.services.duplicates import MOBILE_MARK
from app.services.pipeline import CHANNEL_HANDLE
from app.services.youtube_client import YouTubeError

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
LOTES_DIR = DATA_DIR / "lotes"
MODES = ("mixed", "random", "newest", "all")
# Casos difíciles, en el orden en que se buscan (uno de cada clase antes de repetir).
EDGE_CLASSES = ("sin_descripcion", "con_contactos", "duplicado", "corto", "anterior_a_2022")
SHORT_SECONDS = 60
DEFAULT_POOL = 200   # videos nuevos de los que se leen los metadatos para buscar casos difíciles


class SyncError(RuntimeError):
    """Falla de la sincronización; el mensaje indica módulo y función."""


def _fail(function: str, message: str, exc: Exception | None = None) -> SyncError:
    full = f"[scripts.sync_videos.{function}] {message}"
    logger.error(full)
    return SyncError(full)


def cohort_path(name: str, lotes_dir: Path = LOTES_DIR) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", name or ""):
        raise _fail("cohort_path", f"Nombre de lote inválido: {name!r} (letras, números, guion y guion bajo)")
    return lotes_dir / f"{name}.json"


def load_cohort(path: Path) -> dict:
    """Lee una cohorte guardada (`{"youtube_ids": [...], ...}`)."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        ids = data["youtube_ids"]
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise TypeError("'youtube_ids' debe ser una lista de textos")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise _fail("load_cohort", f"No se pudo leer la cohorte {path}: {exc}") from exc
    return data


def parse_date(value: str | None, option: str) -> str | None:
    """Valida una fecha AAAA-MM-DD de `--since`/`--until` y la devuelve igual; `None` si no se pasó."""
    if value is None:
        return None
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise _fail("parse_date", f"{option} debe ser una fecha AAAA-MM-DD, no {value!r}") from exc
    return value


def in_period(raw: dict, since: str | None, until: str | None) -> bool:
    """¿El video se publicó dentro del periodo? `until` no se incluye. Sin fecha de publicación: fuera si hay periodo."""
    day = (raw.get("published_at") or "")[:10]
    if not day:
        return since is None and until is None
    return (since is None or day >= since) and (until is None or day < until)


def classify(raw: dict, ignored: list[str]) -> list[str]:
    """Clases de caso difícil a las que pertenece un video (metadatos crudos de YouTube)."""
    title, description = raw.get("title") or "", raw.get("description") or ""
    found = []
    if len(description.strip()) < 40:
        found.append("sin_descripcion")
    if contact_candidates.extract_candidates(title, description, ignored):
        found.append("con_contactos")
    if MOBILE_MARK in title:
        found.append("duplicado")
    seconds = youtube_client.parse_duration(raw.get("duration"))
    if seconds is not None and seconds < SHORT_SECONDS:
        found.append("corto")
    published = raw.get("published_at") or ""
    if published[:4].isdigit() and int(published[:4]) < 2022:
        found.append("anterior_a_2022")
    return found


def choose_mixed(pool: list[dict], count: int, edge: int, rng: random.Random, ignored: list[str]) -> tuple[list[dict], dict]:
    """`count` videos del `pool`: primero hasta `edge` casos difíciles (uno por clase) y el resto al azar."""
    by_class: dict[str, list[dict]] = {cls: [] for cls in EDGE_CLASSES}
    for raw in pool:
        for cls in classify(raw, ignored):
            by_class[cls].append(raw)
    chosen: list[dict] = []
    edges: dict[str, str] = {}
    for cls in EDGE_CLASSES:
        if len(edges) >= min(edge, count):
            break
        candidates = [r for r in by_class[cls] if r not in chosen]
        if candidates:
            pick = rng.choice(candidates)
            chosen.append(pick)
            edges[pick["id"]] = cls
    rest = [r for r in pool if r not in chosen]
    rng.shuffle(rest)
    random_part = rest[:max(count - len(chosen), 0)]
    return chosen + random_part, {"edge": edges, "random": [r["id"] for r in random_part]}


def run(args: argparse.Namespace, db: Session, client: httpx.Client, api_key: str) -> int:
    path = cohort_path(args.name, args.lotes_dir)
    if path.exists() and not args.force:
        raise _fail("run", f"Ya existe el lote {args.name!r} ({path.name}); usa otro --name o --force")
    try:
        playlist_id = youtube_client.get_uploads_playlist_id(client, api_key, args.handle)
        all_ids = youtube_client.list_video_ids(client, api_key, playlist_id)   # del más nuevo al más viejo
    except YouTubeError as exc:
        raise _fail("run", f"No se pudo leer el canal: {exc}") from exc

    known = set(db.scalars(select(Video.youtube_video_id)))
    new_ids = [i for i in dict.fromkeys(all_ids) if i not in known]
    print(f"Canal: {len(all_ids)} videos · ya en la BD: {len(all_ids) - len(new_ids)} · nuevos: {len(new_ids)}")
    if not new_ids:
        print("No hay videos nuevos.")
        return 0

    since = parse_date(getattr(args, "since", None), "--since")
    until = parse_date(getattr(args, "until", None), "--until")
    cache: dict[str, dict] = {}
    if since or until:
        try:
            cache = {d["id"]: d for d in youtube_client.get_video_details(client, api_key, new_ids)}
        except YouTubeError as exc:
            raise _fail("run", f"No se pudieron leer las fechas de los videos: {exc}") from exc
        new_ids = [i for i in new_ids if i in cache and in_period(cache[i], since, until)]
        print(f"Periodo {since or 'inicio'} a {until or 'hoy'}: {len(new_ids)} videos nuevos dentro del rango")
        if not new_ids:
            print("No hay videos nuevos en ese periodo.")
            return 0

    def fetch(ids: list[str]) -> list[dict]:
        missing = [i for i in ids if i not in cache]
        if missing:
            cache.update({d["id"]: d for d in youtube_client.get_video_details(client, api_key, missing)})
        return [cache[i] for i in ids if i in cache]

    rng = random.Random(args.seed)
    ignored = contact_filters.load_ignored_patterns()
    composition: dict = {}
    try:
        if args.mode == "all":
            details = fetch(new_ids)
        elif args.mode == "newest":
            details = fetch(new_ids[:args.count])
        else:
            pool_ids = rng.sample(new_ids, min(len(new_ids), max(args.pool, args.count)))
            pool = fetch(pool_ids)
            if args.mode == "random":
                details = rng.sample(pool, min(args.count, len(pool)))
            else:
                details, composition = choose_mixed(pool, args.count, args.edge, rng, ignored)
    except YouTubeError as exc:
        raise _fail("run", f"No se pudieron leer los metadatos: {exc}") from exc

    years = Counter((d.get("published_at") or "")[:4] or "sin fecha" for d in details)
    print(f"Elegidos: {len(details)} · por año: " + ", ".join(f"{y}: {n}" for y, n in sorted(years.items())))
    for cls in EDGE_CLASSES:
        n = sum(1 for c in composition.get("edge", {}).values() if c == cls)
        if n:
            print(f"   caso difícil «{cls}»: {n}")
    if args.dry_run:
        print("SIMULACIÓN: no se guardó nada.")
        return 0

    try:
        for raw in details:
            ingestion.upsert_video(db, raw)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - se deshace todo el lote para no dejarlo a medias
        db.rollback()
        raise _fail("run", f"No se pudieron guardar los videos: {exc}") from exc

    cohort = {
        "name": args.name, "created_at": datetime.now(timezone.utc).isoformat(), "mode": args.mode,
        "seed": args.seed, "since": since, "until": until, "youtube_ids": [d["id"] for d in details], **composition,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cohort, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Guardados {len(details)} videos nuevos (sin analizar). Cohorte: {path}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Trae videos nuevos del canal a la BD, sin analizarlos.")
    p.add_argument("--name", required=True, help="Nombre del lote (se guarda en data/lotes/<nombre>.json)")
    p.add_argument("--mode", choices=MODES, default="mixed")
    p.add_argument("--count", type=int, default=30, help="Cuántos videos (no aplica a --mode all)")
    p.add_argument("--edge", type=int, default=6, help="Casos difíciles a propósito (solo --mode mixed)")
    p.add_argument("--pool", type=int, default=DEFAULT_POOL, help="Videos nuevos entre los que se elige")
    p.add_argument("--seed", type=int, default=None, help="Semilla del azar (para repetir la elección)")
    p.add_argument("--since", default=None, help="Solo videos publicados desde esta fecha (AAAA-MM-DD, incluida)")
    p.add_argument("--until", default=None, help="Solo videos publicados antes de esta fecha (AAAA-MM-DD, no incluida)")
    p.add_argument("--handle", default=CHANNEL_HANDLE)
    p.add_argument("--lotes-dir", type=Path, default=LOTES_DIR)
    p.add_argument("--dry-run", action="store_true", help="Elegir y mostrar; no guardar")
    p.add_argument("--force", action="store_true", help="Sobrescribir un lote con el mismo nombre")
    return p


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    args = build_parser().parse_args(argv)
    if args.count < 1 or args.edge < 0:
        print("ERROR: --count debe ser al menos 1 y --edge no puede ser negativo", file=sys.stderr)
        return 1
    try:
        api_key = get_youtube_api_key()
        with make_session_factory(make_engine())() as db, httpx.Client(timeout=60) as client:
            return run(args, db, client, api_key)
    except (SyncError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
