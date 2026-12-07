"""Pruebas de la exportación a CSV y PDF (Fase 5): tablas, CSV, PDF, contraseña y errores del endpoint."""
import csv
import io
import logging
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.catalogs import ContactRelationship, ContactType, GuestCategory, Program
from app.models.contact import Contact
from app.models.guest import Guest
from app.models.ingestion import StagingGuestCandidate
from app.models.participation import Participation
from app.models.video import Video
from app.services import export as service
from app.services.export import ExportError, build_table, export_file, to_csv
from tests.conftest import API_PASSWORD


def _seed(engine) -> dict:
    """Ana (cantante, Instagram y celular, un video del programa), Beto (sin nada, sin videos) y el
    candidato Carlos (sin revisar) en otro video."""
    with Session(engine) as s:
        singer = GuestCategory(name="Cantante")
        program = Program(name="Programa Uno")
        instagram, phone = ContactType(name="Instagram"), ContactType(name="Celular")
        manager = ContactRelationship(name="manager")
        s.add_all([singer, program, instagram, phone, manager])
        s.flush()
        video = Video(
            youtube_video_id="yt1", title="Entrevista con Ana", source="youtube", program_id=program.id,
            published_at=datetime(2024, 5, 5, 12, tzinfo=timezone.utc), duration_seconds=3725,
        )
        other = Video(youtube_video_id="yt2", title="Otro video", source="youtube")
        s.add_all([video, other])
        s.flush()
        ana = Guest(full_name="Ana Gómez", approx_age=30, categories=[singer])
        beto = Guest(full_name="Beto Ruiz")
        s.add_all([ana, beto])
        s.flush()
        s.add(Participation(guest_id=ana.id, video_id=video.id))
        s.add(Contact(guest_id=ana.id, contact_type_id=instagram.id, value="@ana_secreta"))
        s.add(Contact(guest_id=ana.id, contact_type_id=phone.id, value="5598765432", relationship_id=manager.id))
        s.add(Contact(guest_id=ana.id, contact_type_id=phone.id, value="5500000000", status="rejected"))
        s.add(StagingGuestCandidate(
            video_id=other.id, extracted_name="Carlos Díaz", found_in_title=True, found_in_description=False,
            raw_confidence=0.7, adjusted_confidence=0.7, evidence="Carlos Díaz", extraction_method="regex",
        ))
        s.commit()
        return {"singer": singer.id, "program": program.id, "instagram": instagram.id}


def _rows(content: bytes) -> list[list[str]]:
    text = content.decode("utf-8")
    assert text.startswith("﻿")
    return list(csv.reader(io.StringIO(text.lstrip("﻿"))))


# --- CSV (servicio) -------------------------------------------------------------------------

def test_guests_csv_has_bom_headers_and_one_row_per_guest(api_engine):
    _seed(api_engine)
    with Session(api_engine) as s:
        content, media_type, rows = export_file(s, "guests", "csv", {"scope": "reviewed"})

    assert media_type.startswith("text/csv") and rows == 2
    table = _rows(content)
    assert table[0] == [
        "Estado", "Nombre", "Talento", "Edad", "Alcaldía", "Última participación", "Seguimiento",
        "Contactos", "Participaciones",
    ]
    ana = table[1]
    assert ana[:5] == ["Revisado", "Ana Gómez", "Cantante", "30", ""]
    assert ana[5].startswith("05/05/2024 (hace ") and ana[6] != ""
    assert ana[7] == "Instagram: @ana_secreta | Celular (manager): 5598765432"
    assert "Entrevista con Ana (05/05/2024, Programa Uno) https://www.youtube.com/watch?v=yt1" == ana[8]
    # Beto no tiene participaciones: sin última participación y sin seguimiento.
    assert table[2][:2] == ["Revisado", "Beto Ruiz"] and table[2][5:7] == ["", ""] and table[2][7] == ""


def test_rejected_contacts_are_not_exported(api_engine):
    _seed(api_engine)
    with Session(api_engine) as s:
        content, _, _ = export_file(s, "guests", "csv", {"scope": "reviewed"})
    assert b"5500000000" not in content


def test_unreviewed_guests_are_marked(api_engine):
    _seed(api_engine)
    with Session(api_engine) as s:
        content, _, rows = export_file(s, "guests", "csv", {"scope": "both"})

    assert rows == 3
    carlos = next(r for r in _rows(content) if r[1] == "Carlos Díaz")
    assert carlos[0] == "Sin revisar" and "[Sin revisar]" in carlos[8]
    assert carlos[5:7] == ["", ""]  # sin indicador de re-contacto en lo sin revisar


def test_videos_csv(api_engine):
    _seed(api_engine)
    with Session(api_engine) as s:
        content, _, rows = export_file(s, "videos", "csv", {"scope": "both"})

    table = _rows(content)
    assert rows == 2
    assert table[0] == ["Título", "Fecha", "Duración", "Programa", "Conductores", "Tipo de video", "Alcaldía del evento", "Enlace", "Invitados"]
    by_title = {r[0]: r for r in table[1:]}
    assert by_title["Entrevista con Ana"][1:4] == ["05/05/2024", "1:02:05", "Programa Uno"]
    assert by_title["Entrevista con Ana"][7] == "https://www.youtube.com/watch?v=yt1"
    assert by_title["Entrevista con Ana"][8] == "Ana Gómez"
    assert by_title["Otro video"][8] == "Carlos Díaz (sin revisar)"


def test_filters_apply_to_the_export(api_engine):
    ids = _seed(api_engine)
    with Session(api_engine) as s:
        names = lambda **f: [r[1] for r in _rows(export_file(s, "guests", "csv", f)[0])[1:]]
        assert names(scope="reviewed", q="gomez") == ["Ana Gómez"]
        assert names(scope="reviewed", category_ids=[ids["singer"]]) == ["Ana Gómez"]
        assert names(scope="reviewed", has_contacts=False) == ["Beto Ruiz"]
        assert names(scope="unreviewed") == ["Carlos Díaz"]


def test_formula_injection_is_neutralised(api_engine):
    with Session(api_engine) as s:
        s.add_all([Guest(full_name="=HYPERLINK(\"http://malo\")"), Guest(full_name="+52 nombre"), Guest(full_name="Normal")])
        s.commit()
        table = _rows(export_file(s, "guests", "csv", {})[0])

    names = {r[1] for r in table[1:]}
    assert "'=HYPERLINK(\"http://malo\")" in names and "'+52 nombre" in names and "Normal" in names


def test_export_has_no_row_limit_by_page_but_a_global_cap(api_engine, monkeypatch):
    with Session(api_engine) as s:
        s.add_all(Guest(full_name=f"Invitado {i:03d}") for i in range(150))
        s.commit()
        assert export_file(s, "guests", "csv", {})[2] == 150  # más que una página de 100

        monkeypatch.setattr(service, "EXPORT_MAX_ROWS", 100)
        with pytest.raises(ExportError, match="acota los filtros"):
            export_file(s, "guests", "csv", {})


def test_unknown_view_and_format_are_rejected(api_engine):
    with Session(api_engine) as s:
        with pytest.raises(ExportError, match="Vista desconocida"):
            build_table(s, "todo", {})
        with pytest.raises(ExportError, match="Formato desconocido"):
            export_file(s, "guests", "xlsx", {})


def test_summary_lists_the_filters_by_name(api_engine):
    ids = _seed(api_engine)
    with Session(api_engine) as s:
        table = build_table(s, "guests", {
            "scope": "both", "q": "ana", "category_ids": [ids["singer"]], "program_ids": [ids["program"]],
            "has_contacts": True,
        })
    summary = " ".join(table.summary)
    assert "Revisados y sin revisar" in summary and "Texto: ana" in summary
    assert "Talento: Cantante" in summary and "Programa: Programa Uno" in summary and "Con contacto" in summary


# --- PDF ------------------------------------------------------------------------------------

def test_pdf_is_generated_for_both_views(api_engine):
    pytest.importorskip("reportlab")
    _seed(api_engine)
    with Session(api_engine) as s:
        for view in ("guests", "videos"):
            content, media_type, _ = export_file(s, view, "pdf", {"scope": "both"})
            assert media_type == "application/pdf" and content.startswith(b"%PDF")


def test_pdf_handles_empty_results_emojis_and_markup(api_engine):
    pytest.importorskip("reportlab")
    with Session(api_engine) as s:
        assert export_file(s, "guests", "pdf", {})[0].startswith(b"%PDF")  # sin resultados
        video = Video(youtube_video_id="e1", title="Con emoji 📱 <b>y</b> & más", source="youtube")
        s.add(video)
        s.flush()
        guest = Guest(full_name="Ñandú <script>")
        s.add(guest)
        s.flush()
        s.add(Participation(guest_id=guest.id, video_id=video.id))
        s.commit()
        assert export_file(s, "guests", "pdf", {})[0].startswith(b"%PDF")
        assert export_file(s, "videos", "pdf", {})[0].startswith(b"%PDF")


def test_pdf_trims_long_lists_but_csv_keeps_everything(api_engine):
    pytest.importorskip("reportlab")
    with Session(api_engine) as s:
        guest = Guest(full_name="Gimnasio con muchos videos")
        s.add(guest)
        s.flush()
        for i in range(60):
            video = Video(youtube_video_id=f"m{i}", title=f"Participación número {i} con un título bastante largo", source="youtube")
            s.add(video)
            s.flush()
            s.add(Participation(guest_id=guest.id, video_id=video.id))
        s.commit()

        assert export_file(s, "guests", "pdf", {})[0].startswith(b"%PDF")  # sin LayoutError
        row = _rows(export_file(s, "guests", "csv", {})[0])[1]
        assert row[8].count(" | ") == 59  # el CSV conserva las 60


def test_csv_does_not_need_reportlab(api_engine):
    table = service.ExportTable(title="t", headers=["a"], rows=[["x"]])
    assert to_csv(table).startswith("﻿a".encode("utf-8"))


# --- endpoint -------------------------------------------------------------------------------

def _body(**overrides) -> dict:
    body = {"view": "guests", "format": "csv", "password": API_PASSWORD, "filters": {"scope": "both"}}
    body.update(overrides)
    return body


def test_endpoint_requires_a_session(api_client):
    assert TestClient(api_client.app).post("/export/search", json=_body()).status_code == 401


def test_wrong_password_is_403_without_a_file_and_never_logged(api_client, api_engine, caplog):
    _seed(api_engine)
    with caplog.at_level(logging.INFO):
        response = api_client.post("/export/search", json=_body(password="contraseña-equivocada-999"))

    assert response.status_code == 403
    assert response.json()["detail"] == "Contraseña incorrecta"
    assert "ana_secreta" not in response.text
    assert "contraseña-equivocada-999" not in caplog.text
    assert "Contraseña incorrecta al exportar" in caplog.text


def test_correct_password_downloads_the_csv_with_contacts(api_client, api_engine, caplog):
    _seed(api_engine)
    with caplog.at_level(logging.INFO):
        response = api_client.post("/export/search", json=_body())

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="xlive_invitados_') and disposition.endswith('.csv"')
    assert "@ana_secreta" in response.content.decode("utf-8")
    assert "exportó guests en csv (3 filas" in caplog.text
    assert "ana_secreta" not in caplog.text and API_PASSWORD not in caplog.text


def test_videos_view_and_filters_in_the_body(api_client, api_engine):
    ids = _seed(api_engine)
    response = api_client.post("/export/search", json=_body(
        view="videos", filters={"scope": "both", "program_ids": [ids["program"]]},
    ))

    assert response.status_code == 200
    assert 'filename="xlive_videos_' in response.headers["content-disposition"]
    table = _rows(response.content)
    assert [r[0] for r in table[1:]] == ["Entrevista con Ana"]


def test_pdf_download(api_client, api_engine):
    pytest.importorskip("reportlab")
    _seed(api_engine)
    response = api_client.post("/export/search", json=_body(format="pdf"))

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].endswith('.pdf"')
    assert response.content.startswith(b"%PDF")


def test_invalid_requests_are_422(api_client):
    post = api_client.post
    assert post("/export/search", json=_body(format="xlsx")).status_code == 422
    assert post("/export/search", json=_body(view="todo")).status_code == 422
    assert post("/export/search", json=_body(filters={"scope": "todos"})).status_code == 422
    assert post("/export/search", json={"view": "guests", "format": "csv"}).status_code == 422  # sin contraseña
    assert post("/export/search", json=_body(password="")).status_code == 422


def test_reversed_dates_and_too_many_rows_return_a_clear_422(api_client, api_engine, monkeypatch):
    dates = api_client.post("/export/search", json=_body(
        filters={"published_from": "2025-02-01", "published_to": "2025-01-01"}))
    assert dates.status_code == 422 and "fechas" in dates.json()["detail"]

    with Session(api_engine) as s:
        s.add_all(Guest(full_name=f"Invitado {i}") for i in range(3))
        s.commit()
    monkeypatch.setattr(service, "EXPORT_MAX_ROWS", 2)
    big = api_client.post("/export/search", json=_body(filters={"scope": "reviewed"}))
    assert big.status_code == 422 and "acota los filtros" in big.json()["detail"]
