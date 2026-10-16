"""Los índices del buscador existen en los modelos y la migración 0013 crea los mismos."""
import importlib.util
from pathlib import Path

from sqlalchemy import inspect

from app.db.base import Base
import app.models  # noqa: F401


def _migration():
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0013_search_indexes.py"
    spec = importlib.util.spec_from_file_location("migration_0013", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_models_declare_the_indexes_of_migration_0013(session):
    inspector = inspect(session.get_bind())
    for name, table, column in _migration().INDEXES:
        indexes = {i["name"]: i["column_names"] for i in inspector.get_indexes(table)}
        assert indexes.get(name) == [column], f"Falta el índice {name} en el modelo de {table}"


def test_migration_0013_follows_0012_and_names_follow_the_convention():
    module = _migration()
    assert (module.revision, module.down_revision) == ("0013", "0012")
    for name, table, column in module.INDEXES:
        assert name == f"ix_{table}_{column}"
        assert table in Base.metadata.tables
