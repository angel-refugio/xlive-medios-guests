"""Pruebas de la Fase 6 (opción A, re-contacto): reglas de tiempo, última participación en la búsqueda,
filtro "sin salir hace N meses", validación, endpoint y columnas de la exportación."""
import csv
import io
from datetime import date, datetime, timezone

import pytest
from sqlalchemy.orm import Session

from app.models.guest import Guest
from app.models.ingestion import StagingGuestCandidate
from app.models.participation import Participation
from app.models.video import Video
from app.services import recontact
from app.services.export import export_file
from app.services.search import SearchInputError, search_guests

TODAY = date(2026, 10, 30)


def _at(year, month, day) -> datetime:
    return datetime(year, month, day, 12, tzinfo=timezone.utc)


def _video(session, yt, published_at=None, title="Video", **kwargs) -> Video:
    video = Video(youtube_video_id=yt, title=title, source="youtube", published_at=published_at, **kwargs)
    session.add(video)
    session.flush()
    return video


def _guest(session, name, videos=()) -> Guest:
    guest = Guest(full_name=name)
    session.add(guest)
    session.flush()
    for video in videos:
        session.add(Participation(guest_id=guest.id, video_id=video.id))
    session.flush()
    return guest


def _by_name(result) -> dict[str, dict]:
    return {item["full_name"]: item for item in result[0]}


# --- reglas de tiempo --------------------------------------------------------------------------

def test_months_between_counts_only_complete_months():
    assert recontact.months_between(date(2026, 10, 30), date(2026, 10, 30)) == 0
    assert recontact.months_between(date(2026, 9, 30), date(2026, 10, 30)) == 1
    assert recontact.months_between(date(2026, 9, 30), date(2026, 10, 29)) == 0
    assert recontact.months_between(date(2025, 10, 31), date(2026, 10, 30)) == 11
    assert recontact.months_between(date(2025, 10, 30), date(2026, 10, 30)) == 12
    assert recontact.months_between(date(2020, 5, 4), date(2026, 10, 30)) == 77


def test_months_between_never_goes_negative_for_future_dates():
    assert recontact.months_between(date(2027, 1, 1), date(2026, 10, 30)) == 0


def test_months_ago_handles_year_change_and_short_months():
    assert recontact.months_ago(date(2026, 10, 30), 0) == date(2026, 10, 30)
    assert recontact.months_ago(date(2026, 10, 30), 6) == date(2026, 4, 30)
    assert recontact.months_ago(date(2026, 2, 15), 3) == date(2025, 11, 15)
    assert recontact.months_ago(date(2026, 3, 31), 1) == date(2026, 2, 28)   # febrero no tiene 31
    assert recontact.months_ago(date(2024, 3, 31), 1) == date(2024, 2, 29)   # bisiesto
    assert recontact.months_ago(date(2026, 1, 31), 12) == date(2025, 1, 31)


def test_months_ago_rejects_negative_months():
    with pytest.raises(ValueError, match="negativos"):
        recontact.months_ago(TODAY, -1)


def test_months_between_and_months_ago_agree_on_the_boundary():
    for months in (1, 6, 12, 24):
        boundary = recontact.months_ago(TODAY, months)
        assert recontact.months_between(boundary, TODAY) >= months


@pytest.mark.parametrize(
    "months, level",
    [(0, "recent"), (5, "recent"), (6, "amber"), (11, "amber"), (12, "red"), (60, "red")],
)
def test_level_thresholds(months, level):
    assert recontact.level_for(months) == level


def test_months_text_and_describe():
    assert recontact.months_text(0) == "este mes"
    assert recontact.months_text(1) == "hace 1 mes"
    assert recontact.months_text(17) == "hace 17 meses"

    info = recontact.describe(_at(2025, 5, 5), TODAY)
    assert info["months_since_last"] == 17 and info["recontact_level"] == "red"
    assert info["last_participation_at"] == _at(2025, 5, 5)
    assert recontact.describe(None, TODAY) == {
        "last_participation_at": None, "months_since_last": None, "recontact_level": None,
    }
    # También acepta una fecha sin hora.
    assert recontact.describe(date(2026, 9, 1), TODAY)["recontact_level"] == "recent"


# --- última participación en la búsqueda ---------------------------------------------------------

def _seed_levels(session):
    _guest(session, "Reciente", [_video(session, "r1", _at(2026, 8, 15))])
    _guest(session, "Ámbar", [_video(session, "a1", _at(2026, 3, 30))])
    # Dos videos: cuenta el más reciente, no el primero ni el último en insertarse.
    _guest(session, "Rojo", [_video(session, "o1", _at(2025, 1, 10)), _video(session, "o2", _at(2023, 6, 1))])
    _guest(session, "Sin fecha", [_video(session, "s1", None)])
    _guest(session, "Sin videos")
    session.commit()


def test_each_guest_carries_the_last_participation_and_level(session):
    _seed_levels(session)
    result = _by_name(search_guests(session, today=TODAY))

    assert result["Reciente"]["recontact_level"] == "recent" and result["Reciente"]["months_since_last"] == 2
    assert result["Ámbar"]["recontact_level"] == "amber" and result["Ámbar"]["months_since_last"] == 7
    assert result["Rojo"]["recontact_level"] == "red" and result["Rojo"]["months_since_last"] == 21
    assert result["Rojo"]["last_participation_at"].date() == date(2025, 1, 10)
    for name in ("Sin fecha", "Sin videos"):
        assert result[name]["last_participation_at"] is None
        assert result[name]["months_since_last"] is None and result[name]["recontact_level"] is None


def test_the_last_participation_ignores_the_video_filters(session):
    """Es un dato del invitado: filtrar por un año viejo no lo hace parecer que salió hace años."""
    old, recent = _video(session, "v1", _at(2023, 1, 1)), _video(session, "v2", _at(2026, 9, 1))
    _guest(session, "Ana", [old, recent])
    session.commit()

    item = search_guests(session, published_to=date(2023, 12, 31), today=TODAY)[0][0]
    assert [p["video_id"] for p in item["participations"]] == [old.id]   # la lista sí se filtra
    assert item["last_participation_at"].date() == date(2026, 9, 1)
    assert item["recontact_level"] == "recent"


def test_unreviewed_guests_have_no_recontact_indicator(session):
    video = _video(session, "v1", _at(2024, 1, 1))
    session.add(StagingGuestCandidate(
        video_id=video.id, extracted_name="Carlos Díaz", found_in_title=True, found_in_description=False,
        raw_confidence=0.7, adjusted_confidence=0.7, evidence="Carlos Díaz", extraction_method="regex",
    ))
    # Registrado, pero su único video es una propuesta sin revisar (no hay participación confirmada).
    _guest(session, "Carlos Díaz")
    # Solo candidato, sin registrar.
    session.add(StagingGuestCandidate(
        video_id=video.id, extracted_name="Dora Núñez", found_in_title=True, found_in_description=False,
        raw_confidence=0.7, adjusted_confidence=0.7, evidence="Dora Núñez", extraction_method="regex",
    ))
    session.commit()

    result = _by_name(search_guests(session, scope="both", today=TODAY))
    assert set(result) == {"Carlos Díaz", "Dora Núñez"}
    for item in result.values():
        assert item["recontact_level"] is None and item["last_participation_at"] is None


def test_the_copy_of_a_duplicate_does_not_count_as_a_participation_date(session):
    original = _video(session, "v1", _at(2024, 1, 1), title="Entrevista")
    copy = _video(session, "v2", _at(2026, 9, 1), title="Entrevista 📱", possible_duplicate_of_video_id=original.id)
    _guest(session, "Ana", [original, copy])
    session.commit()

    item = search_guests(session, today=TODAY)[0][0]
    assert item["last_participation_at"].date() == date(2024, 1, 1)
    assert item["recontact_level"] == "red"


# --- filtro "sin salir hace N meses" -----------------------------------------------------------

def _names(result) -> list[str]:
    return [item["full_name"] for item in result[0]]


def test_not_seen_months_keeps_guests_with_that_time_or_more(session):
    _seed_levels(session)

    # Orden alfabético sin acentos: Ámbar, Reciente, Rojo.
    assert _names(search_guests(session, not_seen_months=6, today=TODAY)) == ["Ámbar", "Rojo"]
    assert _names(search_guests(session, not_seen_months=12, today=TODAY)) == ["Rojo"]
    assert _names(search_guests(session, not_seen_months=1, today=TODAY)) == ["Ámbar", "Reciente", "Rojo"]
    assert _names(search_guests(session, not_seen_months=60, today=TODAY)) == []


def test_not_seen_months_excludes_guests_without_a_date_and_agrees_with_the_level(session):
    _seed_levels(session)
    result = search_guests(session, not_seen_months=6, today=TODAY)
    assert "Sin fecha" not in _names(result) and "Sin videos" not in _names(result)
    assert all(item["months_since_last"] >= 6 for item in result[0])
    assert result[1] == 2   # el total cuenta lo mismo que la lista


def test_not_seen_months_includes_the_boundary_day(session):
    on_boundary = _video(session, "v1", _at(2026, 4, 30))    # hace exactamente 6 meses
    day_after = _video(session, "v2", _at(2026, 5, 1))       # un día menos de 6 meses
    _guest(session, "En el límite", [on_boundary])
    _guest(session, "Un día después", [day_after])
    session.commit()

    assert _names(search_guests(session, not_seen_months=6, today=TODAY)) == ["En el límite"]


def test_not_seen_months_leaves_unregistered_candidates_out(session):
    video = _video(session, "v1", _at(2020, 1, 1))
    session.add(StagingGuestCandidate(
        video_id=video.id, extracted_name="Dora Núñez", found_in_title=True, found_in_description=False,
        raw_confidence=0.7, adjusted_confidence=0.7, evidence="Dora Núñez", extraction_method="regex",
    ))
    _guest(session, "Ana", [video])
    session.commit()

    assert _names(search_guests(session, scope="both", not_seen_months=6, today=TODAY)) == ["Ana"]


def test_not_seen_months_combines_with_the_other_filters(session):
    old = _video(session, "v1", _at(2024, 1, 1), title="Entrevista de rap")
    old2 = _video(session, "v2", _at(2024, 2, 1), title="Otra cosa")
    _guest(session, "Ana Rap", [old])
    _guest(session, "Beto Otro", [old2])
    session.commit()

    assert _names(search_guests(session, q="rap", not_seen_months=12, today=TODAY)) == ["Ana Rap"]


@pytest.mark.parametrize("months", [0, -3])
def test_not_seen_months_below_one_is_a_clear_error(session, caplog, months):
    with pytest.raises(SearchInputError, match="al menos 1 mes"):
        search_guests(session, not_seen_months=months)
    assert "app.services.search.search_guests" in caplog.text


# --- endpoint ------------------------------------------------------------------------------------

def _api_seed(engine):
    with Session(engine) as s:
        _guest(s, "Reciente", [_video(s, "r1", datetime.now(timezone.utc))])
        _guest(s, "Viejo", [_video(s, "o1", _at(2020, 1, 1))])
        s.commit()


def test_endpoint_returns_the_recontact_fields_and_filters(api_client, api_engine):
    _api_seed(api_engine)

    items = {i["full_name"]: i for i in api_client.get("/search/guests").json()["items"]}
    assert items["Reciente"]["recontact_level"] == "recent"
    assert items["Viejo"]["recontact_level"] == "red" and items["Viejo"]["months_since_last"] >= 12
    assert items["Viejo"]["last_participation_at"].startswith("2020-01-01")

    body = api_client.get("/search/guests", params={"not_seen_months": 12}).json()
    assert [i["full_name"] for i in body["items"]] == ["Viejo"] and body["total"] == 1


def test_endpoint_rejects_an_invalid_not_seen_months(api_client):
    assert api_client.get("/search/guests", params={"not_seen_months": 0}).status_code == 422
    assert api_client.get("/search/guests", params={"not_seen_months": "mucho"}).status_code == 422


def test_the_videos_search_ignores_not_seen_months(api_client, api_engine):
    _api_seed(api_engine)
    body = api_client.get("/search/videos", params={"not_seen_months": 12}).json()
    assert body["total"] == 2


# --- exportación ---------------------------------------------------------------------------------

def _rows(content: bytes) -> list[list[str]]:
    return list(csv.reader(io.StringIO(content.decode("utf-8").lstrip("﻿"))))


def test_guests_export_has_the_last_participation_and_tracking_columns(api_engine):
    _api_seed(api_engine)
    with Session(api_engine) as s:
        content, _, rows = export_file(s, "guests", "csv", {"scope": "reviewed"})

    table = _rows(content)
    assert rows == 2 and table[0][5:7] == ["Última participación", "Seguimiento"]
    viejo = next(r for r in table if r[1] == "Viejo")
    assert viejo[5].startswith("01/01/2020 (hace ") and viejo[6] == "12 meses o más sin salir"
    reciente = next(r for r in table if r[1] == "Reciente")
    assert reciente[6] == "Reciente"


def test_guests_export_applies_not_seen_months_and_lists_it_in_the_summary(api_engine):
    _api_seed(api_engine)
    with Session(api_engine) as s:
        content, _, rows = export_file(s, "guests", "csv", {"not_seen_months": 12})
        from app.services.export import build_table

        table = build_table(s, "guests", {"not_seen_months": 12})

    assert rows == 1 and [r[1] for r in _rows(content)[1:]] == ["Viejo"]
    assert "Sin salir hace 12 meses o más" in table.summary


def test_videos_export_does_not_break_with_not_seen_months(api_engine):
    _api_seed(api_engine)
    with Session(api_engine) as s:
        from app.services.export import build_table

        table = build_table(s, "videos", {"not_seen_months": 12})

    assert len(table.rows) == 2
    assert not any("Sin salir" in line for line in table.summary)


def test_export_endpoint_accepts_and_validates_not_seen_months(api_client, api_engine):
    from tests.conftest import API_PASSWORD

    _api_seed(api_engine)
    ok = api_client.post("/export/search", json={
        "view": "guests", "format": "csv", "password": API_PASSWORD, "filters": {"not_seen_months": 12},
    })
    assert ok.status_code == 200 and "Viejo" in ok.content.decode("utf-8") and "Reciente" not in ok.content.decode("utf-8")

    bad = api_client.post("/export/search", json={
        "view": "guests", "format": "csv", "password": API_PASSWORD, "filters": {"not_seen_months": 0},
    })
    assert bad.status_code == 422
