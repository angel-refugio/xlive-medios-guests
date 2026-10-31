"""Pruebas de `program_key`: encontrar el programa del catálogo aunque YouTube escriba el nombre con
guiones o espacios distintos (caso real: "Masculina-mente" en el título y "Masculinamente" en el catálogo)."""
import pytest
from sqlalchemy.orm import Session

from app.models.catalogs import Program
from app.services.catalogs import normalize_name, program_key
from tests.test_claude_import import _extraction, _import, _rows, _video
from tests.test_staging_review import _seed_program, _seed_suggestion, _seed_video
from app.models.ingestion import StagingVideoSuggestion
from app.models.video import Video


@pytest.mark.parametrize(
    "a, b",
    [
        ("Masculina-mente", "Masculinamente"),
        ("masculina mente", "MASCULINAMENTE"),
        ("A Lo Mexa", "A-Lo-Mexa"),
        ("Raíz & Cultura", "raiz y cultura"),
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


# --- "&", "and", "y" y letras repetidas ------------------------------------------------------------------

@pytest.mark.parametrize(
    "a, b",
    [
        ("Raíz y Cultura", "Raiz & Cultura"),
        ("Rock & Riders", "Rock and Riders"),
        ("Rock & Riders", "ROCK Y RIDERS"),
        ("Rock and Rul", "Rock and Rull"),
        ("Rock and Rul", "Rock an Rul"),
        ("Rock And Rul", "rock&rul"),
    ],
)
def test_program_key_treats_and_ampersand_y_and_repeated_letters_as_the_same(a, b):
    assert program_key(a) == program_key(b)


@pytest.mark.parametrize(
    "a, b",
    [
        ("Rock and Rul", "Rock and Riders"),
        ("Con Las Estrellas", "Con Las Estrella"),
        ("Expo 2022", "Expo 202"),          # los dígitos repetidos no se juntan
        ("Rock Rul", "Rock and Rul"),       # sin conector es otro nombre
    ],
)
def test_program_key_still_tells_different_programs_apart_after_the_new_rules(a, b):
    assert program_key(a) != program_key(b)


def test_the_current_catalog_programs_keep_distinct_keys():
    names = [
        "Con Las Estrellas", "Inzzania TV", "El Mechero del Abuelo", "Masculinamente", "A Lo Mexa", "Ya Estaba Escrito",
        "MagX Entreteiment", "Expandete TV", "El Show De Shock", "La Brujita Blanca", "A MEDIA VOZ", "V2H TV",
        "Revista Penthouse", "Raiz & Cultura",
    ]
    keys = [program_key(n) for n in names]
    assert len(set(keys)) == len(names)


def test_claude_import_assigns_raiz_y_cultura_to_the_catalog_program_with_an_ampersand(session):
    session.add(Program(name="Raiz & Cultura"))
    _import(session, _video(session, "r1"), _extraction(program="Raíz y Cultura"))
    suggestion = _rows(session, StagingVideoSuggestion)[0]
    assert suggestion.program_name == "Raiz & Cultura" and suggestion.new_program_name is None


def test_a_new_program_proposed_with_other_spellings_keeps_one_name(session):
    for n, spelling in enumerate(["Rock and Rull", "Rock and Rull", "Rock and Rul", "Rock an Rul", "ROCK & RUL"], start=1):
        _import(session, _video(session, f"k{n}"), _extraction(video_id=f"k{n}", program=spelling))
    names = [s.new_program_name for s in _rows(session, StagingVideoSuggestion)]
    assert names == ["Rock and Rull"] * 5          # la ortografía que más se propuso gana
    assert all(s.program_name is None for s in _rows(session, StagingVideoSuggestion))


def test_the_first_spelling_wins_until_another_is_more_frequent(session):
    for n, spelling in enumerate(["Rock and Rul", "Rock and Rull"], start=1):
        _import(session, _video(session, f"w{n}"), _extraction(video_id=f"w{n}", program=spelling))
    assert [s.new_program_name for s in _rows(session, StagingVideoSuggestion)] == ["Rock and Rul", "Rock and Rul"]


def test_different_new_programs_are_not_merged(session):
    for n, program in enumerate(["Rock and Rul", "Rock and Riders", "Rock & Riders"], start=1):
        _import(session, _video(session, f"d{n}"), _extraction(video_id=f"d{n}", program=program))
    assert [s.new_program_name for s in _rows(session, StagingVideoSuggestion)] == [
        "Rock and Rul", "Rock and Riders", "Rock and Riders",
    ]


def test_spellings_already_in_the_database_are_reused_by_a_new_session_import(session):
    session.add_all([
        StagingVideoSuggestion(video_id=_video(session, "e1").id, new_program_name="Música Expansiva"),
        StagingVideoSuggestion(video_id=_video(session, "e2").id, new_program_name="Música Expansiva"),
        StagingVideoSuggestion(video_id=_video(session, "e3").id, new_program_name="Musica Expansiva"),
    ])
    session.flush()
    _import(session, _video(session, "e4"), _extraction(video_id="e4", program="musica expansiva"))
    last = [s for s in _rows(session, StagingVideoSuggestion) if s.video_id == session.query(Video).filter_by(youtube_video_id="e4").one().id][0]
    assert last.new_program_name == "Música Expansiva"


def test_once_the_program_is_in_the_catalog_every_variant_is_assigned_to_it(session):
    session.add(Program(name="Rock and Rul"))
    for n, spelling in enumerate(["Rock and Rull", "Rock an Rul", "rock & rul"], start=1):
        _import(session, _video(session, f"c{n}"), _extraction(video_id=f"c{n}", program=spelling))
    rows = _rows(session, StagingVideoSuggestion)
    assert [s.program_name for s in rows] == ["Rock and Rul"] * 3 and all(s.new_program_name is None for s in rows)
