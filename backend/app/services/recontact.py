"""Seguimiento de re-contacto (Fase 6, opción A): cuánto tiempo lleva un invitado sin salir. Solo lectura.

"Última participación" = fecha del video más reciente (sin contar copias de duplicados) en el que
el invitado tiene una participación REVISADA. No se guarda nada: se calcula con los videos que ya
están. Un invitado sin participaciones revisadas (o con videos sin fecha) no tiene última
participación y no lleva indicador.

Nivel (insignia): `recent` (menos de 6 meses), `amber` (6 a 11 meses) y `red` (12 meses o más).
Los umbrales son propuesta del proyecto y se cambian aquí, en un solo lugar.
"""
import calendar
import logging
from datetime import date, datetime

logger = logging.getLogger(__name__)

AMBER_MONTHS = 6
RED_MONTHS = 12
LEVELS = ("recent", "amber", "red")
LEVEL_LABELS = {
    "recent": "Reciente",
    "amber": f"{AMBER_MONTHS} meses o más sin salir",
    "red": f"{RED_MONTHS} meses o más sin salir",
}


def months_between(since: date, today: date) -> int:
    """Meses completos transcurridos desde `since` hasta `today` (nunca negativo)."""
    months = (today.year - since.year) * 12 + (today.month - since.month)
    if today.day < since.day:
        months -= 1
    return max(months, 0)


def months_ago(today: date, months: int) -> date:
    """La fecha de hace `months` meses; si ese mes es más corto se usa su último día."""
    if months < 0:
        msg = f"Los meses no pueden ser negativos: {months}"
        logger.warning("[app.services.recontact.months_ago] %s", msg)
        raise ValueError(msg)
    index = today.year * 12 + (today.month - 1) - months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(today.day, calendar.monthrange(year, month)[1]))


def level_for(months: int) -> str:
    if months >= RED_MONTHS:
        return "red"
    if months >= AMBER_MONTHS:
        return "amber"
    return "recent"


def months_text(months: int) -> str:
    if months <= 0:
        return "este mes"
    return "hace 1 mes" if months == 1 else f"hace {months} meses"


def describe(last: datetime | date | None, today: date) -> dict:
    """Campos de re-contacto de un invitado a partir de su última participación (o None)."""
    if last is None:
        return {"last_participation_at": None, "months_since_last": None, "recontact_level": None}
    last_day = last.date() if isinstance(last, datetime) else last
    months = months_between(last_day, today)
    return {"last_participation_at": last, "months_since_last": months, "recontact_level": level_for(months)}
