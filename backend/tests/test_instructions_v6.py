"""Pruebas de las instrucciones v6 (borrador: talento del invitado) y de los catálogos reales que se le
dan a Claude con `--from-db --with-catalog`. La v5 sigue siendo la versión por defecto y no cambia."""
import json

import pytest

from app.models.catalogs import GuestCategory, Host, Program
from app.services import claude_extraction as ce
from scripts import run_claude_pilot as pilot
from tests.test_run_claude_pilot import FakeClaude, _args, _claude_en_el_path, _db_videos  # noqa: F401


# --- instrucciones -----------------------------------------------------------------------------

def test_v6_is_available_but_v5_stays_the_default():
    assert "v6" in ce.INSTRUCTIONS_VERSIONS
    assert ce.INSTRUCTIONS_VERSION == "v5"
    assert "v6" in ce.REGEX_CONTACT_VERSIONS and "v5" in ce.REGEX_CONTACT_VERSIONS


def test_v6_adds_the_talent_section_on_top_of_v5():
    v5, v6 = ce.load_instructions(version="v5"), ce.load_instructions(version="v6")
    assert "Talento del invitado" in v6 and "Talento del invitado" not in v5
    assert "known_categories" in v6 and "known_categories" not in v5
    assert '"instructions_version": "v6"' in v6 and "versión v6" in v6
    # Todo lo que ya traía la v5 sigue estando (contactos, catálogos, formato).
    for section in ("## Reglas generales", "## Contactos (ya extraídos por reglas)", "## Formato de salida"):
        assert section in v5 and section in v6


def test_v6_asks_for_literal_evidence_and_forbids_inventing_talent_age_or_borough():
    text = ce.load_instructions(version="v6")
    assert "LITERAL" in text and "category_evidence" in text
    assert "No lo deduzcas" in text
    assert "No extraigas la edad ni la alcaldía" in text


def test_v6_never_names_another_channel():
    assert "otro nombre de canal" in ce.load_instructions(version="v6")  # la regla heredada de la v5


def test_an_unknown_version_still_fails_with_the_module_in_the_message():
    with pytest.raises(ce.ClaudeExtractionError, match=r"load_instructions.*v7"):
        ce.load_instructions(version="v7")


# --- lo que se le manda a Claude ---------------------------------------------------------------------

def _videos():
    return {"a1": {"title": "Serie: Ana", "description": "d", "published_at": None}}


def test_the_prompt_carries_the_known_categories():
    prompt = ce.build_user_prompt(_videos(), ["a1"], known_categories=["Actor", "Cantante"])
    assert json.loads(prompt[prompt.index("{"):])["known_categories"] == ["Actor", "Cantante"]


def test_the_prompt_has_an_empty_category_list_by_default():
    prompt = ce.build_user_prompt(_videos(), ["a1"])
    assert json.loads(prompt[prompt.index("{"):])["known_categories"] == []


# --- catálogos reales de la BD ------------------------------------------------------------------------

def _seed_catalogs(session):
    session.add_all([
        Program(name="Masculinamente"), Program(name="Con Las Estrellas"), Program(name="Vieja Serie", is_active=False),
        Host(name="Raúl"), Host(name="Beto", is_active=False),
        GuestCategory(name="Cantante"), GuestCategory(name="Actor"), GuestCategory(name="Antigua", is_active=False),
    ])
    session.commit()


def _use_session(monkeypatch, session, tmp_path):
    monkeypatch.setattr(pilot, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pilot, "make_engine", lambda: None)
    monkeypatch.setattr(pilot, "make_session_factory", lambda engine: (lambda: session))


def test_from_db_with_catalog_loads_only_the_active_catalogs_sorted(tmp_path, session, monkeypatch):
    _seed_catalogs(session)
    _use_session(monkeypatch, session, tmp_path)
    catalogs = pilot.load_catalogs(_args(tmp_path, "--from-db", "--with-catalog"))
    assert catalogs == {
        "programs": ["Con Las Estrellas", "Masculinamente"], "hosts": ["Raúl"], "categories": ["Actor", "Cantante"],
    }


def test_without_with_catalog_nothing_is_sent_even_from_the_db(tmp_path, session, monkeypatch):
    _seed_catalogs(session)
    _use_session(monkeypatch, session, tmp_path)
    assert pilot.load_catalogs(_args(tmp_path, "--from-db")) == {"programs": [], "hosts": [], "categories": []}


def test_the_reference_catalog_has_no_categories(tmp_path):
    assert pilot.load_catalogs(_args(tmp_path, "--with-catalog"))["categories"] == []


def test_a_real_run_from_the_db_sends_the_real_catalogs_to_claude(tmp_path, session, monkeypatch):
    _seed_catalogs(session)
    _db_videos(session)
    _use_session(monkeypatch, session, tmp_path)
    runner = FakeClaude()
    assert pilot.run(_args(tmp_path, "--from-db", "--with-catalog", "--instructions", "v6"), runner) == 0

    payload = json.loads(runner.prompts[0][runner.prompts[0].index("{"):])
    assert payload["known_programs"] == ["Con Las Estrellas", "Masculinamente"]
    assert payload["known_hosts"] == ["Raúl"] and payload["known_categories"] == ["Actor", "Cantante"]
    saved = json.loads(next((tmp_path / "pilot").glob("batch_*.json")).read_text(encoding="utf-8"))
    assert saved["instructions_version"] == "v6" and saved["with_catalog"] is True


# --- ajustes tras el ensayo de 150 videos (2026-10-30) -----------------------------------------------------

def test_v6_requires_the_host_name_in_that_videos_text():
    text = ce.load_instructions(version="v6")
    assert "ESE video no lo nombra" in text
    assert "`hosts` va vacío" in text


def test_v6_never_takes_the_series_name_or_filler_as_a_guest():
    text = ce.load_instructions(version="v6")
    assert "NUNCA es un invitado" in text
    assert "XXX" in text and "nombres genéricos" in text
