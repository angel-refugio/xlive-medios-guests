"""Búsqueda por conductor: lista, alcances, otros nombres, filtros y copias."""
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.conftest import API_PASSWORD

from app.models.catalogs import Host, HostAlias, Program
from app.models.ingestion import StagingVideoSuggestion
from app.models.video import Video, VideoHost


def _seed(engine):
    with Session(engine) as db:
        rayas, other = Host(name="DJ Rayas"), Host(name="Xell")
        program = Program(name="Con Las Estrellas")
        db.add_all([rayas, other, program])
        db.flush()
        db.add(HostAlias(host_id=rayas.id, name="Rayas", key="rayas"))

        def video(yt, month, **kw):
            item = Video(
                youtube_video_id=yt, title=yt, source="youtube",
                published_at=datetime(2025, month, 1, tzinfo=timezone.utc), **kw,
            )
            db.add(item)
            db.flush()
            return item

        first = video("revisado", 1, program_id=program.id)
        first.host_links.append(VideoHost(host_id=rayas.id))
        for yt, month, status, names in (
            ("propuesto", 2, "pending", ["Rayas"]),
            ("descartado", 3, "rejected", ["DJ Rayas"]),
            ("ajeno", 4, "pending", ["Xell"]),
        ):
            db.add(StagingVideoSuggestion(video_id=video(yt, month).id, status=status, host_names=names))
        db.commit()
        return rayas.id, program.id


def _titles(client, **params):
    response = client.get("/search/by-host", params=params)
    assert response.status_code == 200, response.text
    return [(v["title"], v["host_reviewed"]) for v in response.json()["items"]]


def test_la_lista_solo_trae_conductores_de_videos_revisados(api_client, api_engine):
    rayas, _ = _seed(api_engine)
    assert api_client.get("/search/hosts").json() == [{"id": rayas, "name": "DJ Rayas", "reviewed_videos": 1}]


def test_alcances_y_filtros(api_client, api_engine):
    rayas, program = _seed(api_engine)
    assert _titles(api_client, host_id=rayas) == [("revisado", True)]
    assert _titles(api_client, host_id=rayas, scope="unreviewed") == [("propuesto", False)]
    assert _titles(api_client, host_id=rayas, scope="both") == [("revisado", True), ("propuesto", False)]
    assert _titles(api_client, host_id=rayas, scope="both", program_ids=program) == [("revisado", True)]
    assert _titles(api_client, host_id=rayas, scope="both", published_from="2025-02-01") == [("propuesto", False)]


def test_errores_y_autenticacion(api_client):
    assert api_client.get("/search/by-host", params={"host_id": 999}).status_code == 422
    assert api_client.get("/search/by-host").status_code == 422
    anonymous = TestClient(api_client.app)
    assert anonymous.get("/search/hosts").status_code == 401
    assert anonymous.get("/search/by-host?host_id=1").status_code == 401


def test_exporta_los_videos_del_conductor_con_contrasena(api_client, api_engine):
    rayas, _ = _seed(api_engine)
    body = {"view": "hosts", "format": "csv", "password": API_PASSWORD, "filters": {"scope": "both", "host_id": rayas}}
    response = api_client.post("/export/search", json=body)
    assert response.status_code == 200, response.text
    text = response.content.decode("utf-8-sig")
    assert "revisado" in text and "Video no revisado (conductor propuesto)" in text and "ajeno" not in text
    assert "xlive_conductor_" in response.headers["content-disposition"]
    assert api_client.post("/export/search", json={**body, "format": "pdf"}).content.startswith(b"%PDF")
    assert api_client.post("/export/search", json={**body, "password": "mala"}).status_code == 403
    assert api_client.post("/export/search", json={**body, "filters": {}}).status_code == 422
