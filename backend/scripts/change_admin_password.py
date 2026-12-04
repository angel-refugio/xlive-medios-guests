"""Cambia la contraseña del administrador. La pide dos veces sin mostrarla.

Ejecutar desde backend/ (con la base de datos encendida):
    python -m scripts.change_admin_password            # usuario de ADMIN_USERNAME
    python -m scripts.change_admin_password --user X
"""
import argparse
import getpass
import logging
import os
import sys

from sqlalchemy.exc import SQLAlchemyError

from app.core import config  # noqa: F401  (carga el .env de la raíz)
from app.db.session import make_engine, make_session_factory
from app.services.users import change_password

logger = logging.getLogger(__name__)


def main(argv: list[str] | None = None, ask=getpass.getpass, session_factory=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    parser = argparse.ArgumentParser(description="Cambia la contraseña del administrador.")
    parser.add_argument("--user", default=os.environ.get("ADMIN_USERNAME", ""))
    args = parser.parse_args(argv)
    if not args.user:
        print("[scripts.change_admin_password.main] Indica --user o define ADMIN_USERNAME", file=sys.stderr)
        return 1

    password = ask(f"Nueva contraseña para {args.user!r}: ")
    if password != ask("Repítela: "):
        print("[scripts.change_admin_password.main] Las contraseñas no coinciden; no se cambió nada", file=sys.stderr)
        return 1

    try:
        factory = session_factory or make_session_factory(make_engine())
        with factory() as db:
            change_password(db, args.user, password)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    except (SQLAlchemyError, RuntimeError) as exc:
        # Solo el tipo: el detalle de SQLAlchemy puede incluir el hash.
        print(
            f"[scripts.change_admin_password.main] No se pudo usar la base de datos ({type(exc).__name__}); "
            "revisa que Docker esté encendido",
            file=sys.stderr,
        )
        return 1
    print("Contraseña actualizada.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
