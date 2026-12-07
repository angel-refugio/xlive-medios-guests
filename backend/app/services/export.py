"""Exportación de resultados del buscador a CSV y PDF (Fase 5). Solo lectura.

Reutiliza `search_guests` y `search_videos` (mismos filtros, alcance y vista que la pantalla Buscar) y
exporta TODO el resultado filtrado, no solo una página. A diferencia del buscador, el archivo SÍ lleva
los valores de los contactos: por eso el endpoint pide la contraseña del admin en cada exportación
(ver `app.api.export`). Los valores de contactos nunca se escriben en logs.

Un dato sin revisar (propuesta de la IA) va marcado en el archivo. Cuando falta el dato confirmado de
programa, conductor, talento o contacto, se incluye el propuesto con la marca "(propuesto)".
"""
import csv
import io
import logging
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.catalogs import ContactType, GuestCategory, Host, Program
from app.models.contact import Contact
from app.models.ingestion import StagingContactCandidate, StagingGuestCandidate, StagingVideoSuggestion
from app.models.video import VideoHost
from app.services.catalogs import normalize_name
from app.services.host_names import host_index, official_names
from app.services.recontact import LEVEL_LABELS, months_text
from app.services.search import MAX_PAGE_SIZE, search_guests
from app.services.search_hosts import search_by_host
from app.services.search_videos import search_videos

logger = logging.getLogger(__name__)

EXPORT_MAX_ROWS = 5000
# En el PDF una fila no puede ser más alta que la página: las listas largas se recortan (el CSV va completo).
PDF_MAX_ITEMS = 8
FORMATS = ("csv", "pdf")
VIEWS = ("guests", "videos", "hosts")

MISSING_LABELS = {"category": "talento", "age": "edad", "borough": "alcaldía", "contact": "contacto"}
SCOPE_LABELS = {"reviewed": "Revisados", "unreviewed": "Sin revisar", "both": "Revisados y sin revisar"}
UNREVIEWED_NOTE = (
    "«Sin revisar» y «(propuesto)» = propuesta de la IA que todavía no confirma una persona; no es un dato "
    "confirmado."
)
RECONTACT_NOTE = (
    "«Última participación» es la del video revisado más reciente del invitado; en blanco si no tiene ninguna."
)
CONTACTS_NOTE = "Este archivo contiene datos de contacto protegidos: compártelo solo con quien corresponda."
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

# Una celda es un texto o una lista de textos (varias participaciones, contactos…).
Cell = str | list[str]


class ExportError(ValueError):
    """La exportación no se puede hacer (formato inválido, demasiados resultados, falta una librería)."""


@dataclass
class ExportTable:
    title: str
    headers: list[str]
    rows: list[list[Cell]]
    summary: list[str] = field(default_factory=list)  # filtros aplicados, para el encabezado del PDF
    notes: list[str] = field(default_factory=list)
    # Ancho relativo de cada columna en el PDF.
    widths: list[float] = field(default_factory=list)


# --- armado de las tablas -----------------------------------------------------------------

def _format_date(value: datetime | date | None) -> str:
    return value.strftime("%d/%m/%Y") if value else ""


def _format_duration(seconds: int | None) -> str:
    if seconds is None:
        return ""
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _youtube_url(youtube_video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={youtube_video_id}"


def _fetch_all(search, db: Session, filters: dict) -> list[dict]:
    """Todas las páginas del resultado; si pasa del tope, pide acotar los filtros."""
    items: list[dict] = []
    page = 1
    while True:
        batch, total = search(db, **filters, page=page, page_size=MAX_PAGE_SIZE)
        if total > EXPORT_MAX_ROWS:
            msg = (
                f"Hay {total} resultados y el máximo para exportar es {EXPORT_MAX_ROWS}; "
                "acota los filtros e inténtalo de nuevo"
            )
            logger.warning("[app.services.export._fetch_all] %s", msg)
            raise ExportError(msg)
        items.extend(batch)
        if not batch or len(items) >= total:
            return items
        page += 1


def _contact_values(db: Session, guest_ids: list[int]) -> dict[int, list[str]]:
    """`Tipo: valor` de cada invitado (los rechazados no se exportan). Nunca se registra en logs."""
    if not guest_ids:
        return {}
    result: dict[int, list[str]] = {i: [] for i in guest_ids}
    for start in range(0, len(guest_ids), 500):
        chunk = guest_ids[start:start + 500]
        for contact in db.execute(
            select(Contact).where(Contact.guest_id.in_(chunk), Contact.status != "rejected")
            .options(selectinload(Contact.contact_type), selectinload(Contact.relation))
            .order_by(Contact.guest_id, Contact.id)
        ).scalars():
            label = contact.contact_type.name
            if contact.relation is not None and contact.relation.name != "propio":
                label = f"{label} ({contact.relation.name})"
            result[contact.guest_id].append(f"{label}: {contact.value}")
    return result


def _names(db: Session, model, ids: list[int] | None) -> str:
    if not ids:
        return ""
    rows = db.execute(select(model.name).where(model.id.in_(ids)).order_by(model.name)).scalars()
    return ", ".join(rows)


def _summary(db: Session, filters: dict, total: int) -> list[str]:
    lines = [f"Alcance: {SCOPE_LABELS.get(filters.get('scope', 'reviewed'), '')}"]
    if filters.get("q"):
        lines.append(f"Texto: {filters['q']}")
    for label, model, key in (
        ("Talento", GuestCategory, "category_ids"),
        ("Programa", Program, "program_ids"),
        ("Tipo de contacto", ContactType, "contact_type_ids"),
    ):
        names = _names(db, model, filters.get(key))
        if names:
            lines.append(f"{label}: {names}")
    if filters.get("has_contacts") is True:
        lines.append("Con contacto")
    elif filters.get("has_contacts") is False:
        lines.append("Sin contacto")
    if filters.get("published_from") or filters.get("published_to"):
        lines.append(
            f"Publicados: {_format_date(filters.get('published_from')) or '…'} a "
            f"{_format_date(filters.get('published_to')) or '…'}"
        )
    if filters.get("missing"):
        lines.append("Falta: " + ", ".join(MISSING_LABELS[m] for m in dict.fromkeys(filters["missing"])))
    if filters.get("not_seen_months"):
        lines.append(f"Sin salir hace {filters['not_seen_months']} meses o más")
    lines.append(f"Total: {total}")
    return lines


# --- datos propuestos (sin revisar) ----------------------------------------------------------

PROPOSED = " (propuesto)"


def _chunks(values: list, size: int = 500):
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _video_extras(db: Session, video_ids: list[int]) -> tuple[dict[int, str], dict[int, list[str]]]:
    """(programa propuesto, conductores) por video. Los conductores son los confirmados; si el video
    no tiene, los propuestos. Solo cuentan las sugerencias pendientes."""
    programs: dict[int, str] = {}
    hosts: dict[int, list[str]] = {}
    index = host_index(db)
    ids = list(dict.fromkeys(video_ids))
    for chunk in _chunks(ids):
        for link in db.scalars(select(VideoHost).where(VideoHost.video_id.in_(chunk))):
            hosts.setdefault(link.video_id, []).append(link.host.name)
        for s in db.scalars(select(StagingVideoSuggestion).where(
            StagingVideoSuggestion.video_id.in_(chunk), StagingVideoSuggestion.status == "pending"
        )):
            name = s.program_name or s.new_program_name
            if name:
                programs[s.video_id] = name + PROPOSED
            if s.video_id not in hosts and s.host_names:
                hosts[s.video_id] = [n + PROPOSED for n in official_names(index, s.host_names)]
    return programs, hosts


def _guest_proposals(db: Session, names: list[str]) -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    """(talentos, contactos) pendientes por nombre normalizado de invitado. Nunca se registran en logs."""
    talents: dict[str, dict[str, str]] = {}
    contacts: dict[str, dict[str, str]] = {}
    for chunk in _chunks(list({normalize_name(n) for n in names})):
        for key, talent in db.execute(
            select(StagingGuestCandidate.normalized_name, StagingGuestCandidate.category_match)
            .where(
                StagingGuestCandidate.normalized_name.in_(chunk), StagingGuestCandidate.status == "pending",
                StagingGuestCandidate.category_match.is_not(None),
            ).order_by(StagingGuestCandidate.id)
        ):
            talents.setdefault(key, {}).setdefault(normalize_name(talent), talent)
    wanted = {normalize_name(n) for n in names}
    for contact, candidate_key in db.execute(
        select(StagingContactCandidate, StagingGuestCandidate.normalized_name)
        .outerjoin(StagingGuestCandidate, StagingGuestCandidate.id == StagingContactCandidate.guest_candidate_id)
        .where(StagingContactCandidate.status == "pending")
        .order_by(StagingContactCandidate.id)
    ):
        key = candidate_key or normalize_name(contact.guest_name or "")
        if key in wanted:
            mark = " (propuesto, dudoso)" if contact.doubtful else PROPOSED
            contacts.setdefault(key, {}).setdefault(contact.value, f"{contact.type_hint}: {contact.value}{mark}")
    return (
        {k: list(v.values()) for k, v in talents.items()},
        {k: list(v.values()) for k, v in contacts.items()},
    )


def build_table(db: Session, view: str, filters: dict) -> ExportTable:
    """Tabla con todo el resultado filtrado de la vista "guests" (por invitado) o "videos"."""
    if view not in VIEWS:
        msg = f"Vista desconocida: {view!r} (usa {', '.join(VIEWS)})"
        logger.warning("[app.services.export.build_table] %s", msg)
        raise ExportError(msg)
    filters = dict(filters)
    host_id = filters.pop("host_id", None)
    if view == "hosts":
        return _hosts_table(db, host_id, filters)
    if view == "guests":
        return _guests_table(db, filters)
    return _videos_table(db, filters)


def _last_participation_text(guest: dict) -> str:
    """"05/05/2024 (hace 17 meses)"; vacío si el invitado no tiene participación revisada con fecha."""
    if guest["last_participation_at"] is None:
        return ""
    return f"{_format_date(guest['last_participation_at'])} ({months_text(guest['months_since_last'])})"


def _guests_table(db: Session, filters: dict) -> ExportTable:
    guests = _fetch_all(search_guests, db, filters)
    contacts = _contact_values(db, [g["id"] for g in guests if g["id"] is not None])
    talents, proposed_contacts = _guest_proposals(db, [g["full_name"] for g in guests])
    programs, _hosts = _video_extras(db, [p["video_id"] for g in guests for p in g["participations"]])
    rows: list[list[Cell]] = []
    for g in guests:
        key = normalize_name(g["full_name"])
        talent = ", ".join(c["name"] for c in g["categories"])
        if not talent:
            talent = ", ".join(t + PROPOSED for t in talents.get(key, []))
        participations = []
        for p in g["participations"]:
            detail = ", ".join(x for x in (
                _format_date(p["published_at"]), p["program"] or programs.get(p["video_id"]), p["video_type"]
            ) if x)
            mark = "" if p["reviewed"] else " [Sin revisar]"
            participations.append(
                f"{p['title']}{f' ({detail})' if detail else ''}{mark} {_youtube_url(p['youtube_video_id'])}"
            )
        rows.append([
            "Revisado" if g["status"] == "reviewed" else "Sin revisar",
            g["full_name"],
            talent,
            "" if g["approx_age"] is None else str(g["approx_age"]),
            g["borough"]["name"] if g["borough"] else "",
            _last_participation_text(g),
            LEVEL_LABELS.get(g["recontact_level"], ""),
            (contacts.get(g["id"], []) if g["id"] is not None else []) + proposed_contacts.get(key, []),
            participations,
        ])
    return ExportTable(
        title="X Live Medios — Invitados",
        headers=[
            "Estado", "Nombre", "Talento", "Edad", "Alcaldía", "Última participación", "Seguimiento",
            "Contactos", "Participaciones",
        ],
        rows=rows,
        summary=_summary(db, filters, len(rows)),
        notes=[UNREVIEWED_NOTE, CONTACTS_NOTE, RECONTACT_NOTE],
        widths=[0.06, 0.12, 0.09, 0.04, 0.08, 0.1, 0.08, 0.15, 0.28],
    )


def _videos_table(db: Session, filters: dict) -> ExportTable:
    # "Sin salir hace" y "Falta" son filtros de invitados: la búsqueda de videos no los conoce.
    filters = {k: v for k, v in filters.items() if k not in ("not_seen_months", "missing")}
    videos = _fetch_all(search_videos, db, filters)
    programs, hosts = _video_extras(db, [v["id"] for v in videos])
    rows: list[list[Cell]] = []
    for v in videos:
        rows.append([
            v["title"],
            _format_date(v["published_at"]),
            _format_duration(v["duration_seconds"]),
            v["program"] or programs.get(v["id"], ""),
            hosts.get(v["id"], []),
            v["video_type"] or "",
            v["event_borough"] or "",
            _youtube_url(v["youtube_video_id"]),
            [g["full_name"] + ("" if g["reviewed"] else " (sin revisar)") for g in v["guests"]],
        ])
    return ExportTable(
        title="X Live Medios — Videos",
        headers=["Título", "Fecha", "Duración", "Programa", "Conductores", "Tipo de video", "Alcaldía del evento", "Enlace", "Invitados"],
        rows=rows,
        summary=_summary(db, filters, len(rows)),
        notes=[UNREVIEWED_NOTE],
        widths=[0.18, 0.07, 0.06, 0.1, 0.1, 0.07, 0.08, 0.15, 0.19],
    )


def _hosts_table(db: Session, host_id: int | None, filters: dict) -> ExportTable:
    host = db.get(Host, host_id) if host_id is not None else None
    if host is None:
        msg = "Elige un conductor para exportar"
        logger.warning("[app.services.export._hosts_table] %s (host_id=%s)", msg, host_id)
        raise ExportError(msg)
    # La vista por conductor solo tiene estos filtros.
    used = {k: filters.get(k) for k in ("scope", "program_ids", "published_from", "published_to")}
    used["scope"] = used["scope"] or "reviewed"
    videos = _fetch_all(search_by_host, db, {**used, "host_id": host.id})
    programs, hosts = _video_extras(db, [v["id"] for v in videos])
    rows: list[list[Cell]] = [
        [
            "Revisado" if v["host_reviewed"] else "Video no revisado (conductor propuesto)",
            v["title"],
            _format_date(v["published_at"]),
            v["program"] or programs.get(v["id"], ""),
            hosts.get(v["id"], []),
            [g["full_name"] + ("" if g["reviewed"] else " (sin revisar)") for g in v["guests"]],
            _youtube_url(v["youtube_video_id"]),
        ]
        for v in videos
    ]
    return ExportTable(
        title=f"X Live Medios — Videos de {host.name}",
        headers=["Estado", "Título", "Fecha", "Programa", "Conductores", "Invitados", "Enlace"],
        rows=rows,
        summary=[f"Conductor: {host.name}", *_summary(db, used, len(rows))],
        notes=[UNREVIEWED_NOTE],
        widths=[0.1, 0.22, 0.07, 0.12, 0.13, 0.19, 0.17],
    )


# --- escritura -----------------------------------------------------------------------------

def _csv_safe(text: str) -> str:
    """Evita que Excel interprete una celda como fórmula (inyección de fórmulas en CSV)."""
    return "'" + text if text.startswith(_FORMULA_PREFIXES) else text


def to_csv(table: ExportTable) -> bytes:
    """CSV en UTF-8 con BOM (Excel abre bien los acentos); varias entradas de una celda van con ` | `."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow([_csv_safe(h) for h in table.headers])
    for row in table.rows:
        writer.writerow([_csv_safe(" | ".join(c) if isinstance(c, list) else c) for c in row])
    return ("﻿" + out.getvalue()).encode("utf-8")


def _pdf_text(text: str) -> str:
    """Texto seguro para las fuentes estándar del PDF (cp1252): quita emojis y otros símbolos."""
    return text.encode("cp1252", "ignore").decode("cp1252")


def to_pdf(table: ExportTable, generated_at: datetime | None = None) -> bytes:
    """PDF carta horizontal con la tabla (encabezado repetido en cada página)."""
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import landscape, letter
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:
        msg = "Falta instalar reportlab para generar PDF (pip install -r requirements.txt)"
        logger.error("[app.services.export.to_pdf] %s: %s", msg, exc)
        raise ExportError(msg) from exc
    from xml.sax.saxutils import escape

    generated_at = generated_at or datetime.now()
    styles = getSampleStyleSheet()
    cell = ParagraphStyle("cell", parent=styles["BodyText"], fontSize=7.5, leading=9)
    head = ParagraphStyle("head", parent=cell, textColor=colors.white, fontName="Helvetica-Bold")
    small = ParagraphStyle("small", parent=styles["BodyText"], fontSize=8, leading=10, textColor=colors.HexColor("#444444"))

    def para(value: Cell, style) -> Paragraph:
        parts = value if isinstance(value, list) else [value]
        if len(parts) > PDF_MAX_ITEMS:
            parts = parts[:PDF_MAX_ITEMS] + [f"… y {len(parts) - PDF_MAX_ITEMS} más (completo en el CSV)"]
        return Paragraph("<br/>".join(escape(_pdf_text(p)) for p in parts), style)

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(letter), leftMargin=12 * mm, rightMargin=12 * mm,
        topMargin=12 * mm, bottomMargin=14 * mm, title=_pdf_text(table.title), author="X Live Medios",
    )
    story = [
        Paragraph(escape(_pdf_text(table.title)), styles["Title"]),
        Paragraph(escape(f"Generado el {generated_at:%d/%m/%Y %H:%M}"), small),
        Paragraph(escape(_pdf_text(" · ".join(table.summary))), small),
        Spacer(1, 3 * mm),
    ]
    data = [[para(h, head) for h in table.headers]]
    data += [[para(c, cell) for c in row] for row in table.rows] or [
        [para("Sin resultados", cell)] + [para("", cell)] * (len(table.headers) - 1)
    ]
    available = doc.width
    widths = [available * w / sum(table.widths) for w in table.widths] if table.widths else None
    grid = Table(data, colWidths=widths, repeatRows=1)
    grid.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1d4ed8")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#eef3ff")]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#b8c4e0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(grid)
    story.append(Spacer(1, 3 * mm))
    story += [Paragraph(escape(_pdf_text(n)), small) for n in table.notes]

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.drawRightString(document.pagesize[0] - 12 * mm, 7 * mm, f"Página {document.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


def export_file(db: Session, view: str, fmt: str, filters: dict) -> tuple[bytes, str, int]:
    """Devuelve (contenido, tipo de contenido, número de filas) de la exportación."""
    if fmt not in FORMATS:
        msg = f"Formato desconocido: {fmt!r} (usa {', '.join(FORMATS)})"
        logger.warning("[app.services.export.export_file] %s", msg)
        raise ExportError(msg)
    table = build_table(db, view, filters)
    if fmt == "csv":
        return to_csv(table), "text/csv; charset=utf-8", len(table.rows)
    return to_pdf(table), "application/pdf", len(table.rows)
