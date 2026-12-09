"""Orden de las búsquedas: lo revisado antes que lo propuesto, aunque sea más viejo o vaya después
en el abecedario."""
from datetime import datetime, timezone

from app.models.catalogs import Program
from app.models.guest import Guest
from app.models.ingestion import StagingGuestCandidate, StagingVideoSuggestion
from app.models.participation import Participation
from app.models.video import Video
from app.services.search import search_guests
from app.services.search_videos import search_videos


def _seed(db):
    def video(yt, year):
        item = Video(youtube_video_id=yt, title=yt, source="youtube",
                     published_at=datetime(year, 1, 1, tzinfo=timezone.utc))
        db.add(item)
        db.flush()
        return item

    def candidate(item, name):
        db.add(StagingGuestCandidate(
            video_id=item.id, extracted_name=name, found_in_title=True, found_in_description=False,
            raw_confidence=0.9, adjusted_confidence=0.9, evidence=name, extraction_method="llm",
        ))

    zoe = Guest(full_name="Zoe")
    db.add(zoe)
    db.flush()
    db.add(Participation(guest_id=zoe.id, video_id=video("revisado", 2022).id))
    nuevo = video("propuesto", 2026)
    candidate(nuevo, "Ana")
    candidate(nuevo, "Zoe")
    db.commit()


def test_videos_revisados_primero(session):
    _seed(session)
    items, total = search_videos(session, scope="both")
    assert total == 2 and [v["title"] for v in items] == ["revisado", "propuesto"]
    assert search_videos(session, scope="both", page=2, page_size=1)[0][0]["title"] == "propuesto"


def test_invitados_y_participaciones_revisadas_primero(session):
    _seed(session)
    items, _ = search_guests(session, scope="both")
    assert [g["full_name"] for g in items] == ["Zoe", "Ana"]
    assert [p["reviewed"] for p in items[0]["participations"]] == [True, False]


def test_el_programa_propuesto_solo_sale_si_no_hay_confirmado(session):
    _seed(session)
    nuevo = session.query(Video).filter_by(youtube_video_id="propuesto").one()
    session.add(StagingVideoSuggestion(video_id=nuevo.id, new_program_name="Estrellas"))
    session.commit()

    def video_item():
        return search_videos(session, scope="unreviewed")[0][0]

    assert (video_item()["program"], video_item()["proposed_program"]) == (None, "Estrellas")
    ana = next(g for g in search_guests(session, scope="unreviewed")[0] if g["full_name"] == "Ana")
    assert ana["participations"][0]["proposed_program"] == "Estrellas"

    nuevo.program = Program(name="Con Las Estrellas")
    session.commit()
    assert (video_item()["program"], video_item()["proposed_program"]) == ("Con Las Estrellas", None)


def test_el_filtro_de_programa_incluye_lo_propuesto_salvo_en_revisados(session):
    _seed(session)
    program = Program(name="Con Las Estrellas")
    session.add(program)
    nuevo = session.query(Video).filter_by(youtube_video_id="propuesto").one()
    session.add(StagingVideoSuggestion(video_id=nuevo.id, program_name="con las estrellas"))
    session.commit()

    def titles(scope):
        return [v["title"] for v in search_videos(session, scope=scope, program_ids=[program.id])[0]]

    assert titles("reviewed") == []
    assert titles("unreviewed") == ["propuesto"] == titles("both")
    assert [g["full_name"] for g in search_guests(session, scope="both", program_ids=[program.id])[0]] == ["Zoe", "Ana"]

    nuevo.program = Program(name="Otro")  # lo confirmado manda sobre la propuesta
    session.commit()
    assert titles("both") == []
