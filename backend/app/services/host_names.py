"""Nombres de los conductores: oficial y otros nombres, unión y separación.

Las propuestas de la ingesta nunca se reescriben: el nombre oficial se resuelve al mostrarlas, al
revisarlas y al buscar. `video_hosts.extracted_name` guarda el nombre como venía, y con él se puede
deshacer una unión.
"""
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalogs import Host, HostAlias, Program
from app.models.video import VideoHost
from app.services.catalogs import _ensure_unique, host_key

logger = logging.getLogger(__name__)


class HostNameNotFoundError(LookupError):
    pass


class HostNameError(ValueError):
    pass


def _fail(function: str, message: str, error=HostNameError):
    logger.warning("[app.services.host_names.%s] %s", function, message)
    return error(message)


def host_index(db: Session) -> dict[str, Host]:
    """Clave de cualquier nombre (oficial u otro) → conductor."""
    hosts = {h.id: h for h in db.scalars(select(Host))}
    index = {a.key: hosts[a.host_id] for a in db.scalars(select(HostAlias))}
    index.update({host_key(h.name): h for h in hosts.values()})
    return index


def official_names(index: dict[str, Host], names: list[str]) -> list[str]:
    """Los mismos nombres pero oficiales y sin repetir; los desconocidos quedan como venían."""
    result: dict[str, str] = {}
    for name in names:
        host = index.get(host_key(name))
        official = host.name if host else name
        result.setdefault(host_key(official), official)
    return list(result.values())


def list_aliases(db: Session) -> list[HostAlias]:
    return list(db.scalars(select(HostAlias).order_by(HostAlias.host_id, HostAlias.key)))


def _get_host(db: Session, host_id: int, function: str) -> Host:
    host = db.get(Host, host_id)
    if host is None:
        raise _fail(function, f"No existe el conductor {host_id}", HostNameNotFoundError)
    return host


def add_alias(db: Session, host_id: int, name: str) -> HostAlias:
    host = _get_host(db, host_id, "add_alias")
    name = " ".join(name.split())
    if not name:
        raise _fail("add_alias", "El nombre no puede estar vacío")
    key = host_key(name)
    owner = host_index(db).get(key)
    if owner is not None:
        if owner.id == host.id:
            raise _fail("add_alias", f"{name!r} ya se reconoce como {host.name!r}")
        raise _fail("add_alias", f"{name!r} ya es del conductor {owner.name!r}; usa «Unir con…»")
    alias = HostAlias(host_id=host.id, name=name, key=key)
    db.add(alias)
    db.commit()
    return alias


def merge(db: Session, source_id: int, target_id: int) -> Host:
    """El conductor `source` pasa a ser otro nombre de `target`, con sus videos y programas."""
    if source_id == target_id:
        raise _fail("merge", "No se puede unir un conductor consigo mismo")
    source = _get_host(db, source_id, "merge")
    target = _get_host(db, target_id, "merge")

    for program in db.scalars(select(Program).where(Program.hosts.any(Host.id == source.id))):
        program.hosts.remove(source)
        if target not in program.hosts:
            program.hosts.append(target)

    taken = set(db.scalars(select(VideoHost.video_id).where(VideoHost.host_id == target.id)))
    for link in db.scalars(select(VideoHost).where(VideoHost.host_id == source.id)).all():
        if link.video_id not in taken:
            db.add(VideoHost(
                video_id=link.video_id, host_id=target.id,
                extracted_name=link.extracted_name or source.name,
            ))
        db.delete(link)

    for alias in db.scalars(select(HostAlias).where(HostAlias.host_id == source.id)):
        alias.host_id = target.id
    name, key = source.name, host_key(source.name)
    db.flush()
    db.delete(source)
    db.flush()
    if key != host_key(target.name):
        db.add(HostAlias(host_id=target.id, name=name, key=key))
    db.commit()
    logger.info("[app.services.host_names.merge] %r unido a %r", name, target.name)
    return target


def remove_alias(db: Session, alias_id: int) -> Host | None:
    """Quita otro nombre. Si hay videos guardados con ese nombre, vuelve a ser un conductor aparte
    (se devuelve) y esos videos regresan a él; así se deshace una unión."""
    alias = db.get(HostAlias, alias_id)
    if alias is None:
        raise _fail("remove_alias", f"No existe el nombre {alias_id}", HostNameNotFoundError)
    name, key, official_id = alias.name, alias.key, alias.host_id
    db.delete(alias)
    db.flush()
    links = [
        link for link in db.scalars(select(VideoHost).where(VideoHost.host_id == official_id))
        if link.extracted_name and host_key(link.extracted_name) == key
    ]
    separated = None
    if links:
        _ensure_unique(db, Host, name)
        separated = Host(name=name)
        db.add(separated)
        db.flush()
        for link in links:
            db.add(VideoHost(video_id=link.video_id, host_id=separated.id, extracted_name=link.extracted_name))
            db.delete(link)
    db.commit()
    return separated
