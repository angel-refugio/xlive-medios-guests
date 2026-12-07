"""Nombres de conductores: clave común, otros nombres, unión reversible, revisión y búsqueda."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalogs import Host, Program
from app.models.ingestion import StagingVideoSuggestion
from app.models.video import Video, VideoHost
from app.services import host_names, search_videos
from app.services.catalogs import host_key


def _host(client, name):
    return client.post("/hosts", json={"name": name}).json()


def _video(db, yt, title="Video", **kw):
    video = Video(youtube_video_id=yt, title=title, source="youtube", guest_status="has_guests", **kw)
    db.add(video)
    db.flush()
    return video


def test_la_clave_ignora_mayusculas_acentos_espacios_y_signos():
    assert host_key("DJ Rayas") == host_key("DjRayas") == host_key("d.j. rayás") == "djrayas"


def test_el_catalogo_no_admite_el_mismo_nombre_escrito_distinto(api_client):
    host = _host(api_client, "DJ Rayas")
    assert api_client.post("/hosts", json={"name": "djrayas"}).status_code == 409
    assert api_client.post("/host-aliases", json={"host_id": host["id"], "name": "Rayas"}).status_code == 201
    assert api_client.post("/hosts", json={"name": "RAYAS"}).status_code == 409
    for name in ("rayas", "Dj Rayas", "  "):
        assert api_client.post("/host-aliases", json={"host_id": host["id"], "name": name}).status_code == 422
    assert api_client.post("/host-aliases", json={"host_id": 999, "name": "X"}).status_code == 404


def test_unir_mueve_videos_y_programas_y_se_puede_deshacer(api_client, api_engine):
    official, other = _host(api_client, "DJ Rayas"), _host(api_client, "Rayas")
    with Session(api_engine) as db:
        program = Program(name="P", hosts=[db.get(Host, other["id"])])
        video = _video(db, "a")
        video.host_links.append(VideoHost(host_id=other["id"]))
        db.add(program)
        db.commit()
        video_id, program_id = video.id, program.id

    body = {"source_id": other["id"], "target_id": official["id"]}
    assert api_client.post("/host-aliases/merge", json=body).status_code == 200
    with Session(api_engine) as db:
        assert db.get(Host, other["id"]) is None
        assert [h.id for h in db.get(Program, program_id).hosts] == [official["id"]]
        assert [h.name for h in db.get(Video, video_id).hosts] == ["DJ Rayas"]

    alias = api_client.get("/host-aliases").json()[0]
    removed = api_client.delete(f"/host-aliases/{alias['id']}").json()
    assert removed["separated"]["name"] == "Rayas"
    with Session(api_engine) as db:
        assert [h.name for h in db.get(Video, video_id).hosts] == ["Rayas"]
    same = {"source_id": official["id"], "target_id": official["id"]}
    assert api_client.post("/host-aliases/merge", json=same).status_code == 422


def test_la_revision_muestra_el_nombre_oficial_y_conserva_el_original(api_client, api_engine):
    host = _host(api_client, "DJ Rayas")
    api_client.post("/host-aliases", json={"host_id": host["id"], "name": "Rayas"})
    with Session(api_engine) as db:
        program = Program(name="P")
        db.add(program)
        db.flush()
        video = _video(db, "a", last_ingested_at=None)
        video.guest_status = "pending"
        db.add(StagingVideoSuggestion(video_id=video.id, host_names=["Rayas", "djrayas"]))
        db.commit()
        video_id, program_id = video.id, program.id
        assert host_names.official_names(host_names.host_index(db), ["Rayas", "djrayas", "Otro"]) == ["DJ Rayas", "Otro"]

    response = api_client.post(
        f"/staging/review/videos/{video_id}/resolve",
        json={"program_id": program_id, "host_names": ["DJ Rayas"]},
    )
    assert response.status_code == 200, response.text
    with Session(api_engine) as db:
        link = db.scalars(select(VideoHost)).one()
        assert (link.host_id, link.extracted_name) == (host["id"], "Rayas")
        suggestion = db.scalars(select(StagingVideoSuggestion)).one()
        assert suggestion.host_names == ["Rayas", "djrayas"]  # la propuesta no se reescribe


def test_el_texto_libre_ignora_espacios_y_usa_los_otros_nombres_como_palabra(api_client, api_engine):
    host = _host(api_client, "DJ Rayas")
    api_client.post("/host-aliases", json={"host_id": host["id"], "name": "Rayas"})
    titles = ["Con DjRayas", "con D.J. Rayas", "Hoy Rayas en vivo", "Playeras rayasadas", "Otro video"]
    with Session(api_engine) as db:
        from app.models.guest import Guest
        from app.models.participation import Participation

        guest = Guest(full_name="Ana")
        db.add(guest)
        db.flush()
        for i, title in enumerate(titles):
            db.add(Participation(guest_id=guest.id, video_id=_video(db, str(i), title).id))
        db.commit()

        def found(q):
            return {v["title"] for v in search_videos.search_videos(db, q=q)[0]}

        assert found("dj rayas") == set(titles[:3])
        assert found("DJRAYAS") == set(titles[:3])
        assert found("otro video") == {"Otro video"}
