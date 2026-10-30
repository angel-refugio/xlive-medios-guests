"""Pruebas del filtro «Falta» (fichas por completar): invitados a los que les falta categoría, edad,
alcaldía o contacto. Basta con que falte uno de los datos elegidos."""
import csv
import io

import pytest
from sqlalchemy.orm import Session

from app.models.catalogs import Borough, ContactType, GuestCategory
from app.models.contact import Contact
from app.models.guest import Guest
from app.models.ingestion import StagingGuestCandidate
from app.models.participation import Participation
from app.models.video import Video
from app.services.export import build_table, export_file
from app.services.search import SearchInputError, search_guests


def _seed(session) -> None:
    singer = GuestCategory(name="Cantante")
    borough = Borough(name="Coyoacán")
    phone = ContactType(name="Celular")
    session.add_all([singer, borough, phone])
    session.flush()

    full = Guest(full_name="Completa", approx_age=30, borough_id=borough.id, categories=[singer])
    no_category = Guest(full_name="Sin categoría", approx_age=30, borough_id=borough.id)
    no_age = Guest(full_name="Sin edad", borough_id=borough.id, categories=[singer])
    no_borough = Guest(full_name="Sin alcaldía", approx_age=30, categories=[singer])
    no_contact = Guest(full_name="Sin contacto", approx_age=30, borough_id=borough.id, categories=[singer])
    rejected_only = Guest(full_name="Solo rechazado", approx_age=30, borough_id=borough.id, categories=[singer])
    nothing = Guest(full_name="Nada")
    session.add_all([full, no_category, no_age, no_borough, no_contact, rejected_only, nothing])
    session.flush()
    for guest in (full, no_category, no_age, no_borough):
        session.add(Contact(guest_id=guest.id, contact_type_id=phone.id, value=f"55{guest.id:08d}"))
    session.add(Contact(guest_id=rejected_only.id, contact_type_id=phone.id, value="5500000001", status="rejected"))
    session.commit()


def _names(result) -> list[str]:
    return [item["full_name"] for item in result[0]]


def test_each_field_finds_the_guests_that_lack_it(session):
    _seed(session)
    assert _names(search_guests(session, missing=["category"])) == ["Nada", "Sin categoría"]
    assert _names(search_guests(session, missing=["age"])) == ["Nada", "Sin edad"]
    assert _names(search_guests(session, missing=["borough"])) == ["Nada", "Sin alcaldía"]
    # Un contacto rechazado no cuenta como contacto.
    assert _names(search_guests(session, missing=["contact"])) == ["Nada", "Sin contacto", "Solo rechazado"]


def test_several_fields_mean_any_of_them_not_all(session):
    _seed(session)
    result = _names(search_guests(session, missing=["category", "age"]))
    assert result == ["Nada", "Sin categoría", "Sin edad"]


def test_a_complete_guest_never_shows_up(session):
    _seed(session)
    for fields in (["category"], ["age"], ["borough"], ["contact"], ["category", "age", "borough", "contact"]):
        assert "Completa" not in _names(search_guests(session, missing=fields))


def test_all_four_fields_list_everyone_incomplete(session):
    _seed(session)
    result = _names(search_guests(session, missing=["category", "age", "borough", "contact"]))
    assert result == ["Nada", "Sin alcaldía", "Sin categoría", "Sin contacto", "Sin edad", "Solo rechazado"]


def test_repeated_fields_are_harmless(session):
    _seed(session)
    assert _names(search_guests(session, missing=["age", "age"])) == ["Nada", "Sin edad"]


def test_no_filter_or_an_empty_list_returns_everyone(session):
    _seed(session)
    assert len(search_guests(session)[0]) == 7
    assert len(search_guests(session, missing=[])[0]) == 7


def test_it_combines_with_the_other_filters_and_the_total_matches(session):
    _seed(session)
    items, total = search_guests(session, missing=["age"], q="sin")
    assert [i["full_name"] for i in items] == ["Sin edad"] and total == 1


def test_unregistered_candidates_are_left_out(session):
    video = Video(youtube_video_id="v1", title="Video", source="youtube")
    session.add(video)
    session.flush()
    session.add(StagingGuestCandidate(
        video_id=video.id, extracted_name="Dora Núñez", found_in_title=True, found_in_description=False,
        raw_confidence=0.7, adjusted_confidence=0.7, evidence="Dora Núñez", extraction_method="regex",
    ))
    session.add(Guest(full_name="Ana"))
    session.commit()
    assert _names(search_guests(session, scope="both", missing=["age"])) == ["Ana"]
    assert sorted(_names(search_guests(session, scope="both"))) == ["Ana", "Dora Núñez"]


def test_an_unknown_field_is_a_clear_error_with_the_module(session, caplog):
    with pytest.raises(SearchInputError, match="desconocido"):
        search_guests(session, missing=["color"])
    assert "app.services.search.search_guests" in caplog.text


# --- endpoint y exportación ------------------------------------------------------------------

def test_endpoint_filters_and_validates(api_client, api_engine):
    with Session(api_engine) as s:
        _seed(s)
    body = api_client.get("/search/guests", params={"missing": ["age", "borough"]}).json()
    assert [i["full_name"] for i in body["items"]] == ["Nada", "Sin alcaldía", "Sin edad"] and body["total"] == 3
    assert api_client.get("/search/guests", params={"missing": "color"}).status_code == 422


def test_the_videos_search_ignores_missing(api_client, api_engine):
    with Session(api_engine) as s:
        s.add(Video(youtube_video_id="v1", title="Un video", source="youtube"))
        g = Guest(full_name="Ana")
        s.add(g)
        s.flush()
        s.add(Participation(guest_id=g.id, video_id=s.query(Video).one().id))
        s.commit()
    assert api_client.get("/search/videos", params={"missing": "age"}).json()["total"] == 1


def test_export_applies_missing_and_lists_it_in_the_summary(api_engine):
    with Session(api_engine) as s:
        _seed(s)
        table = build_table(s, "guests", {"missing": ["category", "contact"]})
        content, _, rows = export_file(s, "guests", "csv", {"missing": ["age"]})

    assert "Falta: talento, contacto" in table.summary
    names = [r[1] for r in csv.reader(io.StringIO(content.decode("utf-8").lstrip("﻿")))][1:]
    assert rows == 2 and names == ["Nada", "Sin edad"]


def test_export_of_videos_ignores_missing_and_does_not_print_it(api_engine):
    with Session(api_engine) as s:
        _seed(s)
        table = build_table(s, "videos", {"missing": ["age"]})
    assert not any(line.startswith("Falta") for line in table.summary)


def test_export_endpoint_accepts_and_validates_missing(api_client, api_engine):
    from tests.conftest import API_PASSWORD

    with Session(api_engine) as s:
        _seed(s)
    ok = api_client.post("/export/search", json={
        "view": "guests", "format": "csv", "password": API_PASSWORD, "filters": {"missing": ["borough"]},
    })
    text = ok.content.decode("utf-8")
    assert ok.status_code == 200 and "Sin alcaldía" in text and "Completa" not in text

    bad = api_client.post("/export/search", json={
        "view": "guests", "format": "csv", "password": API_PASSWORD, "filters": {"missing": ["color"]},
    })
    assert bad.status_code == 422
