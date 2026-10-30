"""Pruebas del talento propuesto por la IA (instrucciones v6): solo con evidencia, y solo si esa evidencia
está de verdad en el título o la descripción. Todo sigue siendo candidato hasta que una persona lo revise."""
import importlib.util
import logging
from pathlib import Path

from app.models.catalogs import GuestCategory
from app.models.ingestion import StagingGuestCandidate
from app.schemas.claude_extraction import GuestCandidate, VideoExtraction
from tests.test_claude_import import _import, _rows, _video

TITLE = "Rock and Rull: Ana Pérez"
DESCRIPTION = "Hoy platicamos con Ana Pérez, cantante y compositora de Iztapalapa.\nSíguela en @ana_perez"


def _extraction(guests):
    return VideoExtraction.model_validate({"video_id": "v1", "program": None, "guests": guests})


def _guest(**fields):
    return {"name": "Ana Pérez", "confidence": 0.9, "evidence": "Ana Pérez", **fields}


def _candidate(session) -> StagingGuestCandidate:
    return _rows(session, StagingGuestCandidate)[0]


# --- esquema -----------------------------------------------------------------------------------

def test_a_guest_keeps_the_proposed_category_when_it_has_evidence():
    guest = GuestCandidate(name="Ana Pérez", category="Cantante", category_evidence="Ana Pérez, cantante")
    assert guest.category == "Cantante" and guest.category_evidence == "Ana Pérez, cantante"


def test_a_category_without_evidence_is_dropped_and_logged(caplog):
    with caplog.at_level(logging.WARNING):
        guest = GuestCandidate(name="Ana Pérez", category="Cantante", category_evidence="   ")
    assert guest.category is None
    assert "app.schemas.claude_extraction.GuestCandidate" in caplog.text


def test_guests_without_a_category_still_validate_as_before():
    guest = GuestCandidate(name="Ana Pérez")
    assert guest.category is None and guest.category_evidence == ""
    extraction = _extraction([{"name": "Luis", "confidence": 0.5, "evidence": "Luis"}])
    assert extraction.guests[0].category is None


def test_the_category_is_cleaned_like_other_optional_texts():
    assert GuestCandidate(name="A", category="  ", category_evidence="x").category is None
    assert GuestCandidate(name="A", category="  Creador   de contenido ", category_evidence="x").category == "Creador de contenido"


# --- importador --------------------------------------------------------------------------------

def test_a_catalog_category_is_saved_with_its_canonical_name_and_evidence(session):
    session.add(GuestCategory(name="Cantante"))
    result = _import(
        session, _video(session, title=TITLE, description=DESCRIPTION),
        _extraction([_guest(category="cantante", category_evidence="Ana Pérez, cantante y compositora")]),
    )
    candidate = _candidate(session)
    assert candidate.category_match == "Cantante" and candidate.category_is_new_suggestion is False
    assert candidate.category_evidence == "Ana Pérez, cantante y compositora"
    assert (result.categories, result.categories_discarded) == (1, 0)


def test_a_category_that_is_not_in_the_catalog_is_a_new_suggestion(session):
    session.add(GuestCategory(name="Actor"))
    _import(
        session, _video(session, title=TITLE, description=DESCRIPTION),
        _extraction([_guest(category="Compositora", category_evidence="cantante y compositora")]),
    )
    candidate = _candidate(session)
    assert candidate.category_match == "Compositora" and candidate.category_is_new_suggestion is True


def test_an_inactive_catalog_category_counts_as_a_new_suggestion(session):
    session.add(GuestCategory(name="Cantante", is_active=False))
    _import(
        session, _video(session, title=TITLE, description=DESCRIPTION),
        _extraction([_guest(category="Cantante", category_evidence="cantante y compositora")]),
    )
    assert _candidate(session).category_is_new_suggestion is True


def test_evidence_that_is_not_in_the_text_discards_the_category_but_keeps_the_guest(session, caplog):
    result = _import(
        session, _video(session, title=TITLE, description=DESCRIPTION),
        _extraction([_guest(category="Actriz", category_evidence="reconocida actriz de telenovelas")]),
    )
    candidate = _candidate(session)
    assert candidate.extracted_name == "Ana Pérez"
    assert candidate.category_match is None and candidate.category_evidence is None
    assert candidate.category_is_new_suggestion is False
    assert (result.categories, result.categories_discarded, result.guests) == (0, 1, 1)
    assert "app.services.claude_import.import_video" in caplog.text


def test_the_evidence_match_ignores_case_accents_and_line_breaks(session):
    _import(
        session, _video(session, title=TITLE, description=DESCRIPTION),
        _extraction([_guest(category="Cantante", category_evidence="COMPOSITORA DE IZTAPALAPA. SÍGUELA")]),
    )
    assert _candidate(session).category_match == "Cantante"


def test_the_evidence_can_come_from_the_title(session):
    _import(
        session, _video(session, title="La rapera Ana Pérez en vivo", description=""),
        _extraction([_guest(category="Rapera", category_evidence="La rapera Ana Pérez")]),
    )
    assert _candidate(session).category_match == "Rapera"


def test_a_guest_without_a_category_saves_no_category_fields(session):
    result = _import(session, _video(session, title=TITLE, description=DESCRIPTION), _extraction([_guest()]))
    candidate = _candidate(session)
    assert candidate.category_match is None and candidate.category_evidence is None
    assert candidate.category_is_new_suggestion is False
    assert result.categories == 0 and result.categories_discarded == 0


def test_each_guest_keeps_its_own_category(session):
    session.add_all([GuestCategory(name="Cantante"), GuestCategory(name="Actor")])
    _import(
        session, _video(session, title="Rock: Ana Pérez y Luis Soto", description="Ana Pérez, cantante. Luis Soto, actor."),
        _extraction([
            _guest(category="Cantante", category_evidence="Ana Pérez, cantante"),
            {"name": "Luis Soto", "confidence": 0.9, "evidence": "Luis Soto", "category": "Actor",
             "category_evidence": "Luis Soto, actor"},
        ]),
    )
    by_name = {c.extracted_name: c for c in _rows(session, StagingGuestCandidate)}
    assert by_name["Ana Pérez"].category_match == "Cantante" and by_name["Luis Soto"].category_match == "Actor"


# --- migración -----------------------------------------------------------------------------------

def test_migration_0014_adds_and_drops_the_evidence_column():
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0014_guest_candidate_category_evidence.py"
    spec = importlib.util.spec_from_file_location("migration_0014", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert (module.revision, module.down_revision) == ("0014", "0013")
    assert callable(module.upgrade) and callable(module.downgrade)
