"""Pruebas de `program_key`: encontrar el programa del catálogo aunque YouTube escriba el nombre con
guiones o espacios distintos (caso real: "Masculina-mente" en el título y "Masculinamente" en el catálogo)."""
import pytest
from sqlalchemy.orm import Session

from app.models.catalogs import Program
from app.services.catalogs import normalize_name, program_key
from tests.test_claude_import import _extraction, _import, _rows, _video
from tests.test_staging_review import _seed_program, _seed_suggestion, _seed_video
from app.models.ingestion import StagingVideoSuggestion


@pytest.mark.parametrize(
    "a, b",
    [
        ("Masculina-mente", "Masculinamente"),
        ("masculina mente", "MASCULINAMENTE"),
        ("A Lo Mexa", "A-Lo-Mexa"),
        ("Raíz & Cultura", "raiz cultura"),
        ("  Con   Las Estrellas ", "con-las-estrellas"),
    ],
)
def test_program_key_ignores_hyphens_spaces_accents_and_case(a, b):
    assert program_key(a) == program_key(b)


def test_program_key_still_tells_different_programs_apart():
    assert program_key("Con Las Estrellas") != program_key("Con Las Estrella")
    assert program_key("V2H TV") != program_key("Inzzania TV")


def test_program_key_does_not_change_the_duplicate_rule():
    """`normalize_name` (que usa el catálogo para avisar de duplicados) sigue distinguiendo el guion."""
    assert normalize_name("Masculina-mente") != normalize_name("Masculinamente")


def test_claude_import_assigns_the_catalog_program_when_youtube_writes_a_hyphen(session):
    session.add(Program(name="Masculinamente"))
    _import(session, _video(session), _extraction(program="Masculina-mente"))
    suggestion = _rows(session, StagingVideoSuggestion)[0]
    assert suggestion.program_name == "Masculinamente" and suggestion.new_program_name is None


def test_claude_import_ignores_an_inactive_hyphen_variant(session):
    session.add_all([Program(name="Masculinamente"), Program(name="Masculina-mente", is_active=False)])
    _import(session, _video(session), _extraction(program="Masculina-mente"))
    assert _rows(session, StagingVideoSuggestion)[0].program_name == "Masculinamente"


def test_staging_review_matches_the_suggested_program_with_a_hyphen(api_client, api_engine):
    program_id = _seed_program(api_engine, "Masculinamente")
    video_id, _ = _seed_video(api_engine, guests=[("Ana", 0.9)])
    _seed_suggestion(api_engine, video_id, "Masculina-mente")

    video = api_client.get("/staging/review/videos").json()["items"][0]
    assert video["suggested_program_id"] == program_id
