"""Pruebas del alcance de la búsqueda (Fase 4, paso 2): revisados / no revisados / ambos.

Los "no revisados" son los candidatos pendientes de la IA (`staging_guest_candidates`). Si el
nombre coincide con un invitado registrado, aparecen dentro de ese invitado como participación
sin revisar (`reviewed: False`) y no como resultado aparte.
"""
import importlib.util
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from app.models.catalogs import ContactType, GuestCategory, Program
from app.models.ingestion import StagingGuestCandidate
from app.services.catalogs import normalize_name
from app.services.search import SearchInputError, search_guests
from tests.test_search import _contact, _guest, _names, _video


def _candidate(session, video, name, confidence=0.5, status="pending") -> StagingGuestCandidate:
    candidate = StagingGuestCandidate(
        video_id=video.id, extracted_name=name, found_in_title=True, found_in_description=False,
        raw_confidence=confidence, adjusted_confidence=confidence, evidence=name,
        extraction_method="regex", status=status,
    )
    session.add(candidate)
    session.flush()
    return candidate


def test_candidate_normalized_name_is_filled_and_migration_matches(session):
    candidate = _candidate(session, _video(session, "v1"), "  JOSÉ   Pérez ")
    assert candidate.normalized_name == "jose perez"

    path = (
        Path(__file__).resolve().parents[1]
        / "alembic" / "versions" / "0012_staging_candidate_normalized_name.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0012", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ["José PÉREZ", "  Ñandú   Ruiz ", "ÜBER"]:
        assert module._normalize(name) == normalize_name(name)


def test_unknown_scope_is_rejected(session):
    with pytest.raises(SearchInputError):
        search_guests(session, scope="todos")


def test_default_scope_does_not_include_candidates(session):
    _candidate(session, _video(session, "v1"), "Solo Candidato")
    _guest(session, "Registrada")
    session.commit()

    assert _names(search_guests(session)) == ["Registrada"]
    assert _names(search_guests(session, scope="reviewed")) == ["Registrada"]


def test_unreviewed_groups_candidates_by_normalized_name(session):
    v1 = _video(session, "v1", "Primero", published_at=datetime(2024, 1, 1, tzinfo=timezone.utc))
    v2 = _video(session, "v2", "Segundo", published_at=datetime(2025, 1, 1, tzinfo=timezone.utc))
    _candidate(session, v1, "maría lópez", 0.4)
    _candidate(session, v2, "María López", 0.9)
    _candidate(session, v2, "Pedro Gómez", 0.7)
    _guest(session, "Registrada sin candidatos")
    session.commit()

    items, total = search_guests(session, scope="unreviewed")
    assert total == 2
    assert [i["full_name"] for i in items] == ["María López", "Pedro Gómez"]  # nombre de mayor confianza
    maria = items[0]
    assert maria["id"] is None and maria["status"] == "unreviewed"
    assert maria["categories"] == [] and maria["contact_count"] == 0
    assert [(p["title"], p["reviewed"]) for p in maria["participations"]] == [
        ("Segundo", False), ("Primero", False),
    ]


def test_accepted_and_rejected_candidates_do_not_appear(session):
    video = _video(session, "v1")
    _candidate(session, video, "Aceptado", status="accepted")
    _candidate(session, video, "Rechazado", status="rejected")
    _candidate(session, video, "Pendiente")
    session.commit()

    assert _names(search_guests(session, scope="unreviewed")) == ["Pendiente"]


def test_candidate_with_registered_name_goes_inside_the_guest(session):
    confirmed = _video(session, "v1", "Confirmado")
    pending = _video(session, "v2", "Pendiente de revisar")
    _guest(session, "María López", [confirmed])
    _candidate(session, pending, "maria lopez")
    session.commit()

    # solo revisados: la participación sin revisar no se muestra
    items, total = search_guests(session, scope="reviewed")
    assert total == 1 and [p["title"] for p in items[0]["participations"]] == ["Confirmado"]

    # ambos: un solo resultado, con las dos participaciones marcadas una por una
    items, total = search_guests(session, scope="both")
    assert total == 1
    assert items[0]["id"] is not None and items[0]["status"] == "reviewed"
    assert {p["title"]: p["reviewed"] for p in items[0]["participations"]} == {
        "Confirmado": True, "Pendiente de revisar": False,
    }

    # no revisados: el invitado registrado, solo con la participación sin revisar
    items, total = search_guests(session, scope="unreviewed")
    assert total == 1 and items[0]["full_name"] == "María López"
    assert [(p["title"], p["reviewed"]) for p in items[0]["participations"]] == [
        ("Pendiente de revisar", False),
    ]


def test_both_mixes_registered_and_candidates_sorted_without_repeating(session):
    video = _video(session, "v1")
    _guest(session, "Beto", [video])
    _guest(session, "Dani")
    _candidate(session, video, "Ana")
    _candidate(session, video, "Carlos")
    _candidate(session, video, "beto")  # ya registrado: no es otro resultado
    session.commit()

    items, total = search_guests(session, scope="both")
    assert total == 4
    assert [(i["full_name"], i["status"]) for i in items] == [
        ("Beto", "reviewed"), ("Dani", "reviewed"), ("Ana", "unreviewed"), ("Carlos", "unreviewed"),
    ]
    # el mismo video no se repite como "sin revisar"
    assert [p["reviewed"] for p in items[0]["participations"]] == [True]


def test_same_candidate_twice_in_a_video_counts_once(session):
    video = _video(session, "v1")
    _candidate(session, video, "Ana", 0.3)
    _candidate(session, video, "ANA", 0.8)
    session.commit()

    items, _ = search_guests(session, scope="unreviewed")
    assert len(items) == 1 and len(items[0]["participations"]) == 1
    assert items[0]["full_name"] == "ANA"


def test_candidates_in_copies_of_duplicates_are_hidden(session):
    original = _video(session, "v1", "Entrevista")
    copy = _video(session, "v2", "Entrevista 📱", possible_duplicate_of_video_id=original.id)
    _candidate(session, original, "En ambos")
    _candidate(session, copy, "En ambos")
    _candidate(session, copy, "Solo en la copia")
    session.commit()

    items, total = search_guests(session, scope="unreviewed")
    assert total == 1
    assert [p["title"] for p in items[0]["participations"]] == ["Entrevista"]


def test_filters_without_data_for_candidates_exclude_them(session):
    singer, instagram = GuestCategory(name="Cantante"), ContactType(name="Instagram")
    session.add_all([singer, instagram])
    session.flush()
    video = _video(session, "v1")
    _candidate(session, video, "Candidata")
    _candidate(session, video, "Registrada Con Todo")
    guest = _guest(session, "Registrada Con Todo", categories=[singer], approx_age=30)
    _contact(session, guest, instagram, "@x")
    session.commit()

    def names(**kwargs):
        return _names(search_guests(session, scope="both", **kwargs))

    assert names() == ["Registrada Con Todo", "Candidata"]
    assert names(category_ids=[singer.id]) == ["Registrada Con Todo"]
    assert names(age_min=20) == ["Registrada Con Todo"]
    assert names(has_contacts=True) == ["Registrada Con Todo"]
    assert names(contact_type_ids=[instagram.id]) == ["Registrada Con Todo"]
    assert names(has_contacts=False) == ["Candidata"]


def test_video_and_text_filters_apply_to_candidates(session):
    program = Program(name="Programa")
    session.add(program)
    session.flush()
    in_program = _video(
        session, "v1", "Gran Entrevista", program_id=program.id,
        published_at=datetime(2024, 5, 5, tzinfo=timezone.utc),
    )
    outside = _video(session, "v2", "Otra cosa", published_at=datetime(2022, 5, 5, tzinfo=timezone.utc))
    _candidate(session, in_program, "Ana Gómez")
    _candidate(session, outside, "Beto Ruiz")
    session.commit()

    def names(**kwargs):
        return _names(search_guests(session, scope="unreviewed", **kwargs))

    assert names(program_ids=[program.id]) == ["Ana Gómez"]
    assert names(published_from=date(2023, 1, 1)) == ["Ana Gómez"]
    assert names(published_to=date(2023, 1, 1)) == ["Beto Ruiz"]
    assert names(q="gomez") == ["Ana Gómez"]
    assert names(q="otra cosa") == ["Beto Ruiz"]  # por el título del video
    assert names(q="gomez", program_ids=[program.id]) == ["Ana Gómez"]
    assert names(q="ruiz", program_ids=[program.id]) == []


def test_video_filter_in_both_matches_a_pending_participation_of_a_registered_guest(session):
    program = Program(name="Programa")
    session.add(program)
    session.flush()
    confirmed = _video(session, "v1", "Sin programa")
    pending = _video(session, "v2", "Con programa", program_id=program.id)
    _guest(session, "Ana", [confirmed])
    _candidate(session, pending, "Ana")
    session.commit()

    assert _names(search_guests(session, scope="reviewed", program_ids=[program.id])) == []
    items, _ = search_guests(session, scope="both", program_ids=[program.id])
    assert [(p["title"], p["reviewed"]) for p in items[0]["participations"]] == [
        ("Con programa", False),
    ]


def test_pagination_over_registered_and_candidates(session):
    video = _video(session, "v1")
    for i in range(0, 10, 2):
        _guest(session, f"Invitado {i}")
    for i in range(1, 10, 2):
        _candidate(session, video, f"Invitado {i}")
    session.commit()

    page1, total = search_guests(session, scope="both", page=1, page_size=4)
    page3, _ = search_guests(session, scope="both", page=3, page_size=4)
    assert total == 10
    assert [i["full_name"] for i in page1] == [f"Invitado {n}" for n in (0, 2, 4, 6)]
    assert [i["full_name"] for i in page3] == ["Invitado 7", "Invitado 9"]


def test_text_matches_the_description_of_the_video_of_a_candidate(session):
    video = _video(session, "v1", "Programa", description="Invitado musical #Cumbia")
    other = _video(session, "v2", "Otro programa", description="Sin etiquetas")
    _candidate(session, video, "Ana Gómez")
    _candidate(session, other, "Beto Ruiz")
    session.commit()

    assert _names(search_guests(session, scope="unreviewed", q="#cumbia")) == ["Ana Gómez"]
    assert _names(search_guests(session, scope="unreviewed", q="etiquetas")) == ["Beto Ruiz"]
