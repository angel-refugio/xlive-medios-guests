"""Las exportaciones incluyen los datos propuestos, marcados como tales."""
from sqlalchemy.orm import Session

from app.models.catalogs import Host, Program
from app.models.ingestion import StagingContactCandidate, StagingGuestCandidate, StagingVideoSuggestion
from app.models.video import Video, VideoHost
from app.services.export import build_table


def _seed(db):
    host = Host(name="DJ Rayas")
    video = Video(youtube_video_id="a", title="Video", source="youtube")
    db.add_all([host, video])
    db.flush()
    db.add(StagingVideoSuggestion(video_id=video.id, new_program_name="Estrellas", host_names=["djrayas"]))
    guest = StagingGuestCandidate(
        video_id=video.id, extracted_name="Ana", found_in_title=True, found_in_description=False,
        raw_confidence=0.9, adjusted_confidence=0.9, evidence="Ana", extraction_method="llm",
        category_match="Cantante",
    )
    db.add(guest)
    db.flush()
    db.add(StagingContactCandidate(
        video_id=video.id, guest_candidate_id=guest.id, type_hint="instagram", value="@ana",
        raw_confidence=0.7, extraction_method="regex",
    ))
    db.commit()
    return host, video


def _row(table):
    return dict(zip(table.headers, table.rows[0]))


def test_las_tres_vistas_incluyen_lo_propuesto(session):
    host, _video = _seed(session)
    videos = _row(build_table(session, "videos", {"scope": "unreviewed"}))
    assert videos["Programa"] == "Estrellas (propuesto)"
    assert videos["Conductores"] == ["DJ Rayas (propuesto)"]

    hosts = _row(build_table(session, "hosts", {"scope": "unreviewed", "host_id": host.id}))
    assert hosts["Programa"] == "Estrellas (propuesto)" and hosts["Conductores"] == ["DJ Rayas (propuesto)"]

    guests = _row(build_table(session, "guests", {"scope": "unreviewed"}))
    assert guests["Talento"] == "Cantante (propuesto)"
    assert guests["Contactos"] == ["instagram: @ana (propuesto)"]
    assert "Estrellas (propuesto)" in guests["Participaciones"][0]


def test_lo_confirmado_manda_sobre_lo_propuesto(session):
    host, video = _seed(session)
    video.program = Program(name="Con Las Estrellas")
    video.host_links.append(VideoHost(host_id=host.id))
    session.commit()
    row = _row(build_table(session, "videos", {"scope": "unreviewed"}))
    assert row["Programa"] == "Con Las Estrellas" and row["Conductores"] == ["DJ Rayas"]
