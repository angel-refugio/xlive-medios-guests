"""Pruebas del cambio de contraseña del administrador (servicio y script)."""
import pytest
from sqlalchemy.orm import sessionmaker

from app.core.security import verify_password
from app.services.users import change_password, create_admin
from scripts import change_admin_password

OLD = "clave-segura-123"
NEW = "otra-clave-larga-456"


def test_change_password_replaces_hash(session):
    create_admin(session, "admin", OLD)
    user = change_password(session, "admin", NEW)
    assert verify_password(NEW, user.password_hash)
    assert not verify_password(OLD, user.password_hash)


@pytest.mark.parametrize("username,password", [("admin", "corta"), ("admin", " " * 20), ("nadie", NEW)])
def test_change_password_rejects_invalid(session, username, password):
    user = create_admin(session, "admin", OLD)
    with pytest.raises(ValueError, match="change_password"):
        change_password(session, username, password)
    assert verify_password(OLD, user.password_hash)


def _run(session, answers):
    replies = iter(answers)
    factory = sessionmaker(bind=session.get_bind())
    return change_admin_password.main(["--user", "admin"], ask=lambda _prompt: next(replies), session_factory=factory)


def test_script_changes_password_without_printing_it(session, capsys):
    user = create_admin(session, "admin", OLD)
    assert _run(session, [NEW, NEW]) == 0
    session.refresh(user)
    assert verify_password(NEW, user.password_hash)
    output = capsys.readouterr()
    assert NEW not in output.out + output.err


def test_script_mismatch_changes_nothing(session, capsys):
    user = create_admin(session, "admin", OLD)
    assert _run(session, [NEW, NEW + "x"]) == 1
    session.refresh(user)
    assert verify_password(OLD, user.password_hash)
    assert "no coinciden" in capsys.readouterr().err
