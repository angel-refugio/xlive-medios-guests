"""Pruebas del parámetro `q` de GET /guests y GET /videos (búsqueda al elegir en los selectores)."""
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.guest import Guest
from app.models.video import Video


def _seed(engine):
    with Session(engine) as s:
        s.add_all([
            Guest(full_name="María López"), Guest(full_name="Pedro Gómez"), Guest(full_name="100% Real"),
            Video(youtube_video_id="abc123", title="Entrevista con Lopez", source="youtube"),
            Video(youtube_video_id="xyz789", title="Otro programa", source="youtube"),
            Video(youtube_video_id="pct", title="Descuento del 100% real", source="youtube"),
        ])
        s.commit()


def _names(response):
    return [i.get("full_name") or i["title"] for i in response.json()["items"]]


def test_guests_q_ignores_case_and_accents_and_updates_total(api_client, api_engine):
    _seed(api_engine)

    body = api_client.get("/guests", params={"q": "  LOPEZ "}).json()
    assert [i["full_name"] for i in body["items"]] == ["María López"]
    assert body["total"] == 1
    assert api_client.get("/guests", params={"q": "gomez"}).json()["total"] == 1
    assert api_client.get("/guests", params={"q": "nadie"}).json()["items"] == []


def test_guests_q_is_literal_and_empty_q_lists_everyone(api_client, api_engine):
    _seed(api_engine)

    assert _names(api_client.get("/guests", params={"q": "%"})) == ["100% Real"]
    assert _names(api_client.get("/guests", params={"q": "_"})) == []
    assert api_client.get("/guests", params={"q": "   "}).json()["total"] == 3
    assert api_client.get("/guests").json()["total"] == 3


def test_guests_q_keeps_pagination(api_client, api_engine):
    with Session(api_engine) as s:
        s.add_all(Guest(full_name=f"Ana {i:02d}") for i in range(5))
        s.add(Guest(full_name="Beto"))
        s.commit()

    body = api_client.get("/guests", params={"q": "ana", "page": 2, "page_size": 2}).json()
    assert body["total"] == 5
    assert [i["full_name"] for i in body["items"]] == ["Ana 02", "Ana 03"]


def test_videos_q_matches_title_or_youtube_id(api_client, api_engine):
    _seed(api_engine)

    assert _names(api_client.get("/videos", params={"q": "ENTREVISTA"})) == ["Entrevista con Lopez"]
    assert _names(api_client.get("/videos", params={"q": "xyz789"})) == ["Otro programa"]
    assert api_client.get("/videos", params={"q": "nada"}).json()["total"] == 0
    assert api_client.get("/videos", params={"q": " "}).json()["total"] == 3


def test_videos_q_is_literal_and_combines_with_other_filters(api_client, api_engine):
    _seed(api_engine)

    assert _names(api_client.get("/videos", params={"q": "100%"})) == ["Descuento del 100% real"]
    assert api_client.get("/videos", params={"q": "%", "source": "manual"}).json()["total"] == 0


def test_q_requires_authentication(api_client):
    anonymous = TestClient(api_client.app)
    assert anonymous.get("/guests", params={"q": "a"}).status_code == 401
    assert anonymous.get("/videos", params={"q": "a"}).status_code == 401
