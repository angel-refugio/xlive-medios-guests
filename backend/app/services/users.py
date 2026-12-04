"""Lógica de usuarios: creación del administrador inicial."""
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models.user import ROLE_ADMIN, User

logger = logging.getLogger(__name__)

MIN_PASSWORD_LENGTH = 12


def change_password(db: Session, username: str, new_password: str) -> User:
    """Cambia la contraseña de un usuario existente.

    Lanza ValueError si el usuario no existe o la contraseña es demasiado corta. No cierra las
    sesiones ya abiertas: sus tokens siguen válidos hasta que expiran.
    """
    if len(new_password.strip()) < MIN_PASSWORD_LENGTH:
        msg = f"[app.services.users.change_password] La contraseña debe tener al menos {MIN_PASSWORD_LENGTH} caracteres"
        logger.error(msg)
        raise ValueError(msg)
    user = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if user is None:
        msg = f"[app.services.users.change_password] El usuario {username!r} no existe"
        logger.error(msg)
        raise ValueError(msg)

    user.password_hash = hash_password(new_password)
    db.commit()
    logger.info("[app.services.users.change_password] Contraseña de %r actualizada", username)
    return user


def create_admin(db: Session, username: str, password: str) -> User:
    """Crea el usuario administrador. Lanza ValueError si faltan datos o el usuario ya existe."""
    if not username or not password:
        msg = "[app.services.users.create_admin] Usuario y contraseña son obligatorios"
        logger.error(msg)
        raise ValueError(msg)
    if db.execute(select(User).where(User.username == username)).scalar_one_or_none():
        msg = f"[app.services.users.create_admin] El usuario {username!r} ya existe"
        logger.error(msg)
        raise ValueError(msg)

    user = User(username=username, password_hash=hash_password(password), role=ROLE_ADMIN)
    db.add(user)
    db.commit()
    logger.info("[app.services.users.create_admin] Administrador %r creado", username)
    return user
