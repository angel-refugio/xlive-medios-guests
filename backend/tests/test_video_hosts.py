"""Conductores por video: revisión, edición, duplicados y relleno de lo ya revisado."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalogs import Host, Program
from app.models.ingestion import StagingVideoSuggestion
from app.models.video import Video, VideoHost
from app.services import duplicates
from scripts.backfill_video_hosts import backfill


def _video(db, yt="v1", **kw) -> Video:
    video = Video(youtube_video_id=yt, title=f"Video {yt}", source="youtube", **kw)
    db.add(video)
    db.flush()
    return video


def _links(db, video_id):
    return sorted(
        (link.host.name, link.extracted_name)
        for link in db.scalars(select(VideoHost).where(VideoHost.video_id == video_id))
    )


def test_la_revision_guarda_el_conductor_en_el_video_sin_duplicarlo(api_client, api_engine):
    with Session(api_engine) as db:
        program = Program(name="Con Las Estrellas", hosts=[Host(name="DJ Rayas")])
        db.add(program)
        db.flush()
        video_id, program_id = _video(db).id, program.id
        db.commit()
    for _ in range(2):  # revisar dos veces no duplica ni borra
        response = api_client.post(
            f"/staging/review/videos/{video_id}/resolve",
            json={"program_id": program_id, "host_names": ["dj rayas"]},
        )
        assert response.status_code == 200, response.text
    api_client.post(f"/staging/review/videos/{video_id}/resolve", json={})
    with Session(api_engine) as db:
        assert _links(db, video_id) == [("DJ Rayas", "dj rayas")]


def test_edicion_pone_conserva_y_quita_conductores(api_client):
    rayas = api_client.post("/hosts", json={"name": "DJ Rayas"}).json()
    xell = api_client.post("/hosts", json={"name": "Xell"}).json()
    created = api_client.post(
        "/videos", json={"youtube_video_id": "a", "title": "T", "host_ids": [rayas["id"]]}
    ).json()
    assert [h["name"] for h in created["hosts"]] == ["DJ Rayas"]
    url = f"/videos/{created['id']}"
    assert len(api_client.patch(url, json={"title": "Otro"}).json()["hosts"]) == 1  # no se envía: se conserva
    both = api_client.patch(url, json={"host_ids": [xell["id"], rayas["id"], xell["id"]]}).json()
    assert [h["name"] for h in both["hosts"]] == ["DJ Rayas", "Xell"]
    assert api_client.patch(url, json={"host_ids": []}).json()["hosts"] == []
    assert api_client.patch(url, json={"host_ids": [999]}).status_code == 422


def test_el_video_que_se_conserva_hereda_los_conductores_de_la_copia(session):
    host = Host(name="DJ Rayas")
    session.add(host)
    session.flush()
    keeper, copy = _video(session, "k"), _video(session, "c")
    copy.host_links.append(VideoHost(host_id=host.id, extracted_name="Rayas"))
    session.flush()
    assert duplicates.has_review_work(session, copy)
    duplicates.inherit_review(session, copy, keeper)
    assert _links(session, keeper.id) == [("DJ Rayas", "Rayas")]
    assert _links(session, copy.id) == []


def test_relleno_solo_agrega_lo_aprobado_y_primero_simula(session):
    program = Program(name="Con Las Estrellas", hosts=[Host(name="DJ Rayas")])
    session.add(program)
    session.flush()
    accepted = _video(session, "a", program_id=program.id)
    pending = _video(session, "p", program_id=program.id)
    unknown = _video(session, "u", program_id=program.id)
    for video, status, names in (
        (accepted, "accepted", ["dj rayas", "Alguien"]),
        (pending, "pending", ["DJ Rayas"]),
        (unknown, "accepted", ["Alguien"]),
    ):
        session.add(StagingVideoSuggestion(video_id=video.id, status=status, host_names=names))
    session.commit()

    added, without = backfill(session)
    assert [v.id for v, _ in added] == [accepted.id] and [v.id for v in without] == [unknown.id]
    assert _links(session, accepted.id) == []

    backfill(session, apply=True)
    assert _links(session, accepted.id) == [("DJ Rayas", "dj rayas")]
    assert _links(session, pending.id) == []
    assert backfill(session)[0] == []  # idempotente
