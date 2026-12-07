"""Pruebas del endpoint GET /search/guests: autenticación, validación, forma de la respuesta,
filtros por query string, alcances y que nunca salgan valores de contactos."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.catalogs import ContactType, GuestCategory, Program
from app.models.contact import Contact
from app.models.guest import Guest
from app.models.ingestion import StagingGuestCandidate
from app.models.participation import Participation
from app.models.video import Video


def _seed(engine) -> dict:
    """Ana (cantante, con Instagram, en un video del programa), Beto (sin nada) y el candidato
    Carlos (sin revisar)."""
    with Session(engine) as s:
        singer = GuestCategory(name="Cantante")
        program = Program(name="Programa Uno")
        instagram = ContactType(name="Instagram")
        s.add_all([singer, program, instagram])
        s.flush()
        video = Video(
            youtube_video_id="v1", title="Entrevista con Ana", source="youtube",
            program_id=program.id, published_at=datetime(2024, 5, 5, tzinfo=timezone.utc),
        )
        other = Video(youtube_video_id="v2", title="Otro video", source="youtube")
        s.add_all([video, other])
        s.flush()
        ana = Guest(full_name="Ana Gómez", approx_age=30, categories=[singer])
        beto = Guest(full_name="Beto Ruiz")
        s.add_all([ana, beto])
        s.flush()
        s.add(Participation(guest_id=ana.id, video_id=video.id))
        s.add(Contact(guest_id=ana.id, contact_type_id=instagram.id, value="@ana_secreta"))
        s.add(StagingGuestCandidate(
            video_id=other.id, extracted_name="Carlos Díaz", found_in_title=True,
            found_in_description=False, raw_confidence=0.7, adjusted_confidence=0.7,
            evidence="Carlos Díaz", extraction_method="regex",
        ))
        s.commit()
        return {"singer": singer.id, "program": program.id, "instagram": instagram.id}


def test_requires_authentication(api_client):
    anonymous = TestClient(api_client.app)
    assert anonymous.get("/search/guests").status_code == 401


def test_default_search_returns_reviewed_guests_with_the_expected_shape(api_client, api_engine):
    ids = _seed(api_engine)

    body = api_client.get("/search/guests").json()
    assert body["total"] == 2 and body["page"] == 1 and body["page_size"] == 20
    ana, beto = body["items"]
    assert [ana["full_name"], beto["full_name"]] == ["Ana Gómez", "Beto Ruiz"]
    assert ana["status"] == "reviewed" and ana["approx_age"] == 30 and ana["borough"] is None
    assert ana["categories"] == [{"id": ids["singer"], "name": "Cantante"}]
    assert ana["contact_count"] == 1 and ana["contact_types"] == ["Instagram"]
    assert ana["participations"] == [{
        "video_id": ana["participations"][0]["video_id"], "youtube_video_id": "v1",
        "title": "Entrevista con Ana", "published_at": "2024-05-05T00:00:00",
        "program": "Programa Uno", "proposed_program": None, "video_type": None, "event_borough": None, "reviewed": True,
    }]
    assert beto["contact_count"] == 0 and beto["participations"] == []


def test_contact_values_never_appear_in_the_response(api_client, api_engine):
    _seed(api_engine)
    response = api_client.get("/search/guests", params={"scope": "both"})
    assert "ana_secreta" not in response.text


def test_scopes_over_the_api(api_client, api_engine):
    _seed(api_engine)

    def names(scope):
        return [i["full_name"] for i in api_client.get("/search/guests", params={"scope": scope}).json()["items"]]

    assert names("reviewed") == ["Ana Gómez", "Beto Ruiz"]
    assert names("unreviewed") == ["Carlos Díaz"]
    assert names("both") == ["Ana Gómez", "Beto Ruiz", "Carlos Díaz"]
    candidate = api_client.get("/search/guests", params={"scope": "unreviewed"}).json()["items"][0]
    assert candidate["id"] is None and candidate["status"] == "unreviewed"
    assert candidate["participations"][0]["reviewed"] is False


def test_filters_by_query_string(api_client, api_engine):
    ids = _seed(api_engine)

    def names(**params):
        return [i["full_name"] for i in api_client.get("/search/guests", params=params).json()["items"]]

    assert names(q="gomez") == ["Ana Gómez"]
    assert names(category_ids=[ids["singer"]]) == ["Ana Gómez"]
    assert names(program_ids=[ids["program"]]) == ["Ana Gómez"]
    assert names(has_contacts="true") == ["Ana Gómez"]
    assert names(has_contacts="false") == ["Beto Ruiz"]
    assert names(contact_type_ids=[ids["instagram"]]) == ["Ana Gómez"]
    assert names(published_from="2024-01-01", published_to="2024-12-31") == ["Ana Gómez"]
    assert names(age_min=25, age_max=35) == ["Ana Gómez"]
    assert names(category_ids=[ids["singer"], 9999]) == ["Ana Gómez"]  # varias opciones = cualquiera
    assert names(q="nadie") == []


def test_pagination(api_client, api_engine):
    with Session(api_engine) as s:
        s.add_all(Guest(full_name=f"Invitado {i:02d}") for i in range(25))
        s.commit()

    body = api_client.get("/search/guests", params={"page": 3, "page_size": 10}).json()
    assert body["total"] == 25 and body["page"] == 3 and body["page_size"] == 10
    assert [i["full_name"] for i in body["items"]] == [f"Invitado {n:02d}" for n in range(20, 25)]


def test_invalid_parameters_are_rejected(api_client):
    get = api_client.get
    assert get("/search/guests", params={"scope": "todos"}).status_code == 422
    assert get("/search/guests", params={"page": 0}).status_code == 422
    assert get("/search/guests", params={"page_size": 101}).status_code == 422
    assert get("/search/guests", params={"age_min": -1}).status_code == 422
    assert get("/search/guests", params={"age_max": 500}).status_code == 422
    assert get("/search/guests", params={"published_from": "ayer"}).status_code == 422
    assert get("/search/guests", params={"category_ids": "abc"}).status_code == 422


def test_reversed_ranges_return_422_with_a_clear_message(api_client):
    age = api_client.get("/search/guests", params={"age_min": 50, "age_max": 10})
    assert age.status_code == 422 and "edad" in age.json()["detail"]

    dates = api_client.get(
        "/search/guests", params={"published_from": "2025-02-01", "published_to": "2025-01-01"}
    )
    assert dates.status_code == 422 and "fechas" in dates.json()["detail"]
