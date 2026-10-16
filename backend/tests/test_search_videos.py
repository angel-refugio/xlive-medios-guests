"""Pruebas de la búsqueda por video (servicio y endpoint GET /search/videos): alcances,
filtros de video y de invitado, candidatos de la IA, copias de duplicados y contactos (solo conteo)."""
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.catalogs import ContactType, GuestCategory, Program
from app.services.search import SearchInputError
from app.services.search_videos import search_videos
from tests.test_search import _contact, _guest, _video
from tests.test_search_scope import _candidate


def _titles(result) -> list[str]:
    return [item["title"] for item in result[0]]


# --- alcance reviewed ----------------------------------------------------------------------

def test_reviewed_lists_videos_with_confirmed_guests_newest_first(session):
    old = _video(session, "v1", "Viejo", published_at=datetime(2023, 1, 1, tzinfo=timezone.utc))
    new = _video(session, "v2", "Nuevo", published_at=datetime(2025, 1, 1, tzinfo=timezone.utc))
    undated = _video(session, "v3", "Sin fecha")
    _video(session, "v4", "Sin invitados", published_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    _guest(session, "Ana", [old, new, undated])
    session.commit()

    items, total = search_videos(session)
    assert total == 3
    assert [i["title"] for i in items] == ["Nuevo", "Viejo", "Sin fecha"]
    assert items[0]["guests"] == [{
        "id": items[0]["guests"][0]["id"], "full_name": "Ana", "status": "reviewed",
        "reviewed": True, "categories": [], "contact_count": 0,
    }]


def test_reviewed_ignores_pending_candidates(session):
    video = _video(session, "v1", "Con candidato")
    _candidate(session, video, "Solo Candidato")
    session.commit()

    assert search_videos(session)[1] == 0


def test_video_fields_and_guest_details(session):
    program = Program(name="Programa Uno")
    singer, instagram = GuestCategory(name="Cantante"), ContactType(name="Instagram")
    session.add_all([program, singer, instagram])
    session.flush()
    video = _video(session, "yt1", "Entrevista", program_id=program.id, duration_seconds=3600,
                   published_at=datetime(2024, 5, 5, tzinfo=timezone.utc))
    ana = _guest(session, "Ana", [video], categories=[singer])
    _contact(session, ana, instagram, "@ana_secreta")
    session.commit()

    item = search_videos(session)[0][0]
    assert (item["youtube_video_id"], item["program"], item["duration_seconds"]) == ("yt1", "Programa Uno", 3600)
    assert item["video_type"] is None and item["event_borough"] is None
    assert item["guests"][0]["categories"] == ["Cantante"]
    assert item["guests"][0]["contact_count"] == 1
    assert "ana_secreta" not in repr(item)


# --- alcance unreviewed / both -------------------------------------------------------------

def test_unreviewed_and_both_show_candidates_marked_as_not_reviewed(session):
    video = _video(session, "v1", "Mixto")
    _guest(session, "Beto", [video])
    _candidate(session, video, "Carlos", 0.4)
    _candidate(session, video, "CARLOS", 0.9)
    _candidate(session, video, "beto")  # ya registrado: es Beto con participación sin revisar... pero ya confirmada
    only_cand = _video(session, "v2", "Solo candidatos")
    _candidate(session, only_cand, "Dani")
    session.commit()

    assert _titles(search_videos(session, scope="reviewed")) == ["Mixto"]
    assert sorted(_titles(search_videos(session, scope="unreviewed"))) == ["Mixto", "Solo candidatos"]

    items, total = search_videos(session, scope="both")
    assert total == 2
    mixed = next(i for i in items if i["title"] == "Mixto")
    assert [(g["full_name"], g["status"], g["reviewed"]) for g in mixed["guests"]] == [
        ("Beto", "reviewed", True), ("CARLOS", "unreviewed", False),
    ]
    only = next(i for i in items if i["title"] == "Solo candidatos")
    assert only["guests"][0]["id"] is None


def test_candidate_with_registered_name_appears_as_that_guest_not_reviewed(session):
    confirmed = _video(session, "v1", "Confirmado")
    pending = _video(session, "v2", "Pendiente")
    ana = _guest(session, "María López", [confirmed])
    _candidate(session, pending, "maria lopez")
    session.commit()

    item = next(i for i in search_videos(session, scope="both")[0] if i["title"] == "Pendiente")
    assert item["guests"] == [{
        "id": ana.id, "full_name": "María López", "status": "reviewed", "reviewed": False,
        "categories": [], "contact_count": 0,
    }]
    assert _titles(search_videos(session, scope="reviewed")) == ["Confirmado"]


def test_accepted_and_rejected_candidates_do_not_count(session):
    video = _video(session, "v1")
    _candidate(session, video, "Aceptado", status="accepted")
    _candidate(session, video, "Rechazado", status="rejected")
    session.commit()

    assert search_videos(session, scope="both")[1] == 0


def test_copies_of_duplicates_are_hidden(session):
    original = _video(session, "v1", "Entrevista")
    copy = _video(session, "v2", "Entrevista 📱", possible_duplicate_of_video_id=original.id)
    _guest(session, "Ana", [original, copy])
    _candidate(session, copy, "Carlos")
    session.commit()

    assert _titles(search_videos(session, scope="both")) == ["Entrevista"]


# --- filtros de video ----------------------------------------------------------------------

def test_video_filters_program_and_dates(session):
    program = Program(name="Programa")
    session.add(program)
    session.flush()
    a = _video(session, "v1", "En programa", program_id=program.id,
               published_at=datetime(2024, 5, 5, tzinfo=timezone.utc))
    b = _video(session, "v2", "Fuera", published_at=datetime(2022, 5, 5, tzinfo=timezone.utc))
    _guest(session, "Ana", [a, b])
    session.commit()

    assert _titles(search_videos(session, program_ids=[program.id])) == ["En programa"]
    assert _titles(search_videos(session, published_from=date(2023, 1, 1))) == ["En programa"]
    assert _titles(search_videos(session, published_to=date(2023, 1, 1))) == ["Fuera"]
    with pytest.raises(SearchInputError):
        search_videos(session, published_from=date(2025, 1, 2), published_to=date(2025, 1, 1))
    with pytest.raises(SearchInputError):
        search_videos(session, scope="todos")


# --- texto ---------------------------------------------------------------------------------

def test_text_matches_title_or_a_guest_name(session):
    # El nombre se compara sin acentos; el título solo sin importar mayúsculas (límite conocido).
    _guest(session, "María López", [_video(session, "v1", "Programa de cocina")])
    _guest(session, "Pedro", [_video(session, "v2", "Entrevista con Lopez")])
    _guest(session, "Otro", [_video(session, "v3", "Sin relación")])
    session.commit()

    assert sorted(_titles(search_videos(session, q="lopez"))) == ["Entrevista con Lopez", "Programa de cocina"]
    assert _titles(search_videos(session, q="COCINA")) == ["Programa de cocina"]
    assert _titles(search_videos(session, q="relacion")) == []  # el título "relación" lleva acento
    assert _titles(search_videos(session, q="nadie")) == []


def test_text_also_finds_candidates_by_name(session):
    video = _video(session, "v1", "Video")
    _candidate(session, video, "Ñandú Pérez")
    session.commit()

    assert _titles(search_videos(session, scope="both", q="nandu")) == ["Video"]
    assert _titles(search_videos(session, scope="reviewed", q="nandu")) == []


# --- filtros de invitado --------------------------------------------------------------------

def test_guest_filters_need_one_guest_that_meets_them_but_show_everyone(session):
    singer, instagram = GuestCategory(name="Cantante"), ContactType(name="Instagram")
    session.add_all([singer, instagram])
    session.flush()
    video = _video(session, "v1", "Con cantante")
    other = _video(session, "v2", "Sin cantante")
    ana = _guest(session, "Ana", [video], categories=[singer])
    _guest(session, "Beto", [video, other])
    _contact(session, ana, instagram, "@ana")
    session.commit()

    result = search_videos(session, category_ids=[singer.id])
    assert _titles(result) == ["Con cantante"]
    assert [g["full_name"] for g in result[0][0]["guests"]] == ["Ana", "Beto"]
    assert _titles(search_videos(session, contact_type_ids=[instagram.id])) == ["Con cantante"]
    assert _titles(search_videos(session, has_contacts=True)) == ["Con cantante"]
    assert _titles(search_videos(session, has_contacts=False)) == ["Sin cantante"]


def test_pure_candidates_have_no_talent_or_contacts(session):
    singer = GuestCategory(name="Cantante")
    session.add(singer)
    session.flush()
    video = _video(session, "v1", "Solo candidato")
    _candidate(session, video, "Carlos")
    session.commit()

    assert _titles(search_videos(session, scope="both")) == ["Solo candidato"]
    assert _titles(search_videos(session, scope="both", category_ids=[singer.id])) == []
    assert _titles(search_videos(session, scope="both", has_contacts=True)) == []
    assert _titles(search_videos(session, scope="both", has_contacts=False)) == ["Solo candidato"]


def test_pagination_returns_total(session):
    for i in range(25):
        _guest(session, f"Invitado {i}", [_video(session, f"v{i}", f"Video {i:02d}",
               published_at=datetime(2024, 1, 1 + i, tzinfo=timezone.utc))])
    session.commit()

    page3, total = search_videos(session, page=3, page_size=10)
    assert total == 25
    assert len(page3) == 5 and page3[0]["title"] == "Video 04"


# --- endpoint ------------------------------------------------------------------------------

def _seed_api(engine):
    with Session(engine) as s:
        program = Program(name="Programa Uno")
        s.add(program)
        s.flush()
        video = _video(s, "yt1", "Entrevista con Ana", program_id=program.id,
                       published_at=datetime(2024, 5, 5, tzinfo=timezone.utc))
        other = _video(s, "yt2", "Otro video")
        _guest(s, "Ana Gómez", [video])
        _candidate(s, other, "Carlos Díaz")
        s.commit()
        return program.id


def test_endpoint_requires_authentication(api_client):
    assert TestClient(api_client.app).get("/search/videos").status_code == 401


def test_endpoint_shape_scopes_and_filters(api_client, api_engine):
    program_id = _seed_api(api_engine)

    body = api_client.get("/search/videos").json()
    assert (body["total"], body["page"], body["page_size"]) == (1, 1, 20)
    item = body["items"][0]
    assert item["title"] == "Entrevista con Ana" and item["program"] == "Programa Uno"
    assert item["guests"][0]["full_name"] == "Ana Gómez" and item["guests"][0]["reviewed"] is True

    both = api_client.get("/search/videos", params={"scope": "both"}).json()
    assert both["total"] == 2
    assert api_client.get("/search/videos", params={"scope": "unreviewed"}).json()["items"][0]["guests"][0]["id"] is None
    assert api_client.get("/search/videos", params={"scope": "both", "program_ids": [program_id]}).json()["total"] == 1
    assert api_client.get("/search/videos", params={"scope": "both", "q": "carlos"}).json()["total"] == 1


def test_endpoint_validates_parameters(api_client):
    get = api_client.get
    assert get("/search/videos", params={"scope": "todos"}).status_code == 422
    assert get("/search/videos", params={"page": 0}).status_code == 422
    assert get("/search/videos", params={"page_size": 101}).status_code == 422
    dates = get("/search/videos", params={"published_from": "2025-02-01", "published_to": "2025-01-01"})
    assert dates.status_code == 422 and "fechas" in dates.json()["detail"]


def test_text_matches_description_and_hashtags_of_the_video(session):
    _guest(session, "Ana", [_video(session, "v1", "Entrevista", description="Rap en vivo #RapMexicano")])
    _guest(session, "Beto", [_video(session, "v2", "Otro", description="Cocina #Receta")])
    _guest(session, "Carla", [_video(session, "v3", "Sin descripción")])
    session.commit()

    assert _titles(search_videos(session, q="#rapmexicano")) == ["Entrevista"]
    assert _titles(search_videos(session, q="receta")) == ["Otro"]
    assert _titles(search_videos(session, q="en vivo")) == ["Entrevista"]
    assert _titles(search_videos(session, q="zzz")) == []
