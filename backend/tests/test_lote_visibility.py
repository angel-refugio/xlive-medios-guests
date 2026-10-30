"""Un lote recién importado se ve y se exporta ya, como «sin revisar», sin que nadie haya revisado nada.

Camino completo con la API: videos nuevos (como los trae `sync_videos`) → importación de lo que extrajo Claude →
Buscar (por invitado y por video) → Exportar a CSV → Staging Review. Es lo que se ve desde el celular durante el lote.
"""
import csv
import io

from sqlalchemy.orm import Session

from app.models.catalogs import GuestCategory
from app.models.video import Video
from app.schemas.claude_extraction import VideoExtraction
from app.services import claude_import as ci
from tests.conftest import API_PASSWORD

TITLE = "Serie Uno: Ana Pérez"
DESCRIPTION = "Hoy platicamos con Ana Pérez, cantante de Iztapalapa.\nSíguela en https://instagram.com/ana_perez"


def _import_lote(engine) -> None:
    """Un video nuevo (sin `last_ingested_at`, como lo deja `sync_videos`) y lo que extrajo la v6 de él."""
    with Session(engine) as s:
        s.add(GuestCategory(name="Cantante"))
        video = Video(youtube_video_id="n1", title=TITLE, description=DESCRIPTION, source="youtube")
        s.add(video)
        s.flush()
        assert video.last_ingested_at is None
        extraction = VideoExtraction.model_validate({
            "video_id": "n1", "program": None,
            "guests": [{"name": "Ana Pérez", "confidence": 0.9, "evidence": "Ana Pérez", "category": "Cantante",
                        "category_evidence": "Ana Pérez, cantante de Iztapalapa"}],
        })
        ci.import_video(s, video, extraction, extractor="claude_code", instructions_version="v6")
        s.commit()


def _search(client, path, **params):
    return client.get(path, params=params).json()


def _csv_rows(response) -> list[list[str]]:
    return list(csv.reader(io.StringIO(response.content.decode("utf-8").lstrip("﻿"))))


def _export(client, view, **filters):
    return client.post("/export/search", json={
        "view": view, "format": "csv", "password": API_PASSWORD, "filters": filters,
    })


def test_the_imported_guest_shows_up_as_unreviewed_and_not_as_reviewed(api_client, api_engine):
    _import_lote(api_engine)

    unreviewed = _search(api_client, "/search/guests", scope="unreviewed")
    assert [g["full_name"] for g in unreviewed["items"]] == ["Ana Pérez"]
    guest = unreviewed["items"][0]
    assert guest["status"] == "unreviewed" and guest["id"] is None
    assert guest["participations"][0]["title"] == TITLE and guest["participations"][0]["reviewed"] is False
    assert guest["recontact_level"] is None                       # sin indicador en lo sin revisar

    assert _search(api_client, "/search/guests")["total"] == 0                       # revisados: nada
    assert [g["full_name"] for g in _search(api_client, "/search/guests", scope="both")["items"]] == ["Ana Pérez"]


def test_the_imported_video_shows_up_in_the_video_view_as_unreviewed(api_client, api_engine):
    _import_lote(api_engine)

    videos = _search(api_client, "/search/videos", scope="unreviewed")
    assert [v["title"] for v in videos["items"]] == [TITLE]
    assert videos["items"][0]["guests"][0]["reviewed"] is False
    assert _search(api_client, "/search/videos")["total"] == 0


def test_the_text_search_finds_the_new_lote_by_name_title_and_description(api_client, api_engine):
    _import_lote(api_engine)
    for text in ("Ana Pérez", "serie uno", "iztapalapa"):
        assert _search(api_client, "/search/guests", scope="unreviewed", q=text)["total"] == 1, text


def test_the_unreviewed_lote_can_be_exported_and_is_marked_as_unreviewed(api_client, api_engine):
    _import_lote(api_engine)

    guests = _export(api_client, "guests", scope="unreviewed")
    assert guests.status_code == 200
    header, *rows = _csv_rows(guests)
    assert header[:2] == ["Estado", "Nombre"] and len(rows) == 1
    assert rows[0][0] == "Sin revisar" and rows[0][1] == "Ana Pérez" and "[Sin revisar]" in rows[0][-1]

    videos = _export(api_client, "videos", scope="unreviewed")
    _, *video_rows = _csv_rows(videos)
    assert len(video_rows) == 1 and video_rows[0][0] == TITLE and "(sin revisar)" in video_rows[0][-1]


def test_exporting_only_what_is_reviewed_leaves_the_lote_out(api_client, api_engine):
    _import_lote(api_engine)
    _, *rows = _csv_rows(_export(api_client, "guests", scope="reviewed"))
    assert rows == []


def test_the_pdf_export_of_the_unreviewed_lote_works_too(api_client, api_engine):
    _import_lote(api_engine)
    response = api_client.post("/export/search", json={
        "view": "guests", "format": "pdf", "password": API_PASSWORD, "filters": {"scope": "unreviewed"},
    })
    assert response.status_code == 200 and response.content.startswith(b"%PDF")


def test_the_lote_is_ready_for_review_with_the_proposed_talent_and_its_evidence(api_client, api_engine):
    _import_lote(api_engine)
    review = api_client.get("/staging/review/videos").json()
    assert review["total"] == 1
    candidate = review["items"][0]["guest_candidates"][0]
    assert candidate["extracted_name"] == "Ana Pérez" and candidate["category_match"] == "Cantante"
    assert candidate["category_is_new_suggestion"] is False
    assert candidate["category_evidence"] == "Ana Pérez, cantante de Iztapalapa"


def test_importing_marks_the_video_as_analyzed_so_it_is_not_picked_up_again(api_client, api_engine):
    _import_lote(api_engine)
    with Session(api_engine) as s:
        assert s.query(Video).one().last_ingested_at is not None
