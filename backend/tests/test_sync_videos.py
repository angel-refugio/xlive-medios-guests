"""Pruebas de `scripts/sync_videos`: elegir y traer videos nuevos del canal sin analizarlos (lote de prueba y
carga masiva). YouTube se simula; no se toca la red."""
import json
import random

import pytest
from sqlalchemy import select

from app.models.video import Video
from scripts import sync_videos as sv

LONG = "Descripción larga de un episodio de la serie, con bastante texto para que no cuente como vacía."


def _raw(i: int, **over) -> dict:
    data = {
        "id": f"v{i:03d}", "title": f"Serie: Episodio {i}", "description": LONG, "published_at": "2024-05-05T12:00:00Z",
        "duration": "PT10M", "tags": [], "channel_id": "c1", "channel_title": "X Live Medios",
        "thumbnail_url": "https://img/x.jpg",
    }
    data.update(over)
    return data


def _channel(videos: list[dict]):
    """Reemplaza las llamadas a YouTube por un canal de mentira (del más nuevo al más viejo)."""

    def fake_details(client, key, ids):
        by_id = {v["id"]: v for v in videos}
        return [by_id[i] for i in ids if i in by_id]

    return {
        "get_uploads_playlist_id": lambda client, key, handle: "PL",
        "list_video_ids": lambda client, key, playlist: [v["id"] for v in videos],
        "get_video_details": fake_details,
    }


@pytest.fixture()
def channel(monkeypatch):
    def install(videos):
        for name, fn in _channel(videos).items():
            monkeypatch.setattr(sv.youtube_client, name, fn)
        return videos

    return install


def _args(tmp_path, *extra):
    return sv.build_parser().parse_args(["--name", "lote", "--lotes-dir", str(tmp_path), *extra])


def _ids(session) -> list[str]:
    return sorted(session.scalars(select(Video.youtube_video_id)))


# --- clasificación de casos difíciles ----------------------------------------------------------------

def test_classify_flags_each_hard_case():
    assert sv.classify(_raw(1), []) == []
    assert "sin_descripcion" in sv.classify(_raw(1, description=""), [])
    assert "con_contactos" in sv.classify(_raw(1, description=LONG + "\nSíguela en @ana_perez"), [])
    assert "duplicado" in sv.classify(_raw(1, title="Serie: Episodio 1 📱"), [])
    assert "corto" in sv.classify(_raw(1, duration="PT45S"), [])
    assert "anterior_a_2022" in sv.classify(_raw(1, published_at="2021-03-01T00:00:00Z"), [])
    assert "anterior_a_2022" not in sv.classify(_raw(1, published_at="2022-01-01T00:00:00Z"), [])


def test_classify_respects_the_ignored_contacts():
    text = LONG + "\nTransmitido por https://streamyard.com/pal/d/123"
    assert "con_contactos" in sv.classify(_raw(1, description=text), [])
    assert "con_contactos" not in sv.classify(_raw(1, description=text), ["streamyard.com"])


# --- elección mixta ------------------------------------------------------------------------------------

def _mixed_pool():
    pool = [_raw(i) for i in range(40)]
    pool[3] = _raw(3, description="")
    pool[7] = _raw(7, description=LONG + " @cuenta_demo")
    pool[11] = _raw(11, title="Serie: Episodio 11 📱")
    pool[15] = _raw(15, duration="PT30S")
    pool[19] = _raw(19, published_at="2020-02-02T00:00:00Z")
    return pool


def test_choose_mixed_takes_one_of_each_hard_case_and_fills_the_rest_at_random():
    chosen, composition = sv.choose_mixed(_mixed_pool(), 12, 6, random.Random(1), [])
    assert len(chosen) == 12 and len({c["id"] for c in chosen}) == 12
    assert sorted(composition["edge"].values()) == sorted(sv.EDGE_CLASSES)
    assert len(composition["edge"]) == 5                    # solo hay cinco clases
    assert len(composition["random"]) == 7
    assert set(composition["random"]).isdisjoint(composition["edge"])


def test_choose_mixed_never_exceeds_the_edge_limit_or_the_count():
    _, composition = sv.choose_mixed(_mixed_pool(), 12, 2, random.Random(1), [])
    assert len(composition["edge"]) == 2 and len(composition["random"]) == 10
    chosen, composition = sv.choose_mixed(_mixed_pool(), 3, 6, random.Random(1), [])
    assert len(chosen) == 3 and len(composition["edge"]) == 3 and composition["random"] == []


def test_choose_mixed_without_hard_cases_is_all_random_and_reproducible():
    pool = [_raw(i) for i in range(30)]
    first, _ = sv.choose_mixed(pool, 10, 6, random.Random(5), [])
    again, comp = sv.choose_mixed(pool, 10, 6, random.Random(5), [])
    assert [c["id"] for c in first] == [c["id"] for c in again] and comp["edge"] == {}


def test_choose_mixed_with_a_small_pool_returns_what_there_is():
    chosen, _ = sv.choose_mixed([_raw(1), _raw(2)], 10, 6, random.Random(1), [])
    assert len(chosen) == 2


# --- sincronizar ---------------------------------------------------------------------------------------

def test_sync_saves_only_new_videos_without_analyzing_them(session, channel, tmp_path, capsys):
    channel([_raw(i) for i in range(10)])
    session.add(Video(youtube_video_id="v001", title="Ya estaba", source="youtube"))
    session.commit()

    assert sv.run(_args(tmp_path, "--count", "4", "--seed", "3"), session, None, "key") == 0
    new = session.scalars(select(Video).where(Video.title != "Ya estaba")).all()
    assert len(new) == 4 and "v001" not in {v.youtube_video_id for v in new}
    assert all(v.last_ingested_at is None and v.source == "youtube" and v.guest_status == "pending" for v in new)
    assert "nuevos: 9" in capsys.readouterr().out


def test_sync_writes_the_cohort_with_ids_and_composition(session, channel, tmp_path):
    channel(_mixed_pool())
    assert sv.run(_args(tmp_path, "--count", "10", "--seed", "1"), session, None, "key") == 0
    cohort = sv.load_cohort(tmp_path / "lote.json")
    assert len(cohort["youtube_ids"]) == 10 and cohort["mode"] == "mixed" and cohort["seed"] == 1
    assert set(cohort["youtube_ids"]) == set(_ids(session))
    assert set(cohort["edge"]) | set(cohort["random"]) == set(cohort["youtube_ids"])


def test_dry_run_chooses_and_shows_but_saves_nothing(session, channel, tmp_path, capsys):
    channel([_raw(i) for i in range(10)])
    assert sv.run(_args(tmp_path, "--count", "4", "--dry-run"), session, None, "key") == 0
    assert _ids(session) == [] and not (tmp_path / "lote.json").exists()
    assert "SIMULACIÓN" in capsys.readouterr().out


def test_the_same_seed_repeats_the_choice(session, channel, tmp_path):
    channel([_raw(i) for i in range(50)])
    sv.run(_args(tmp_path, "--count", "5", "--seed", "9", "--name", "a"), session, None, "key")
    first = sv.load_cohort(tmp_path / "a.json")["youtube_ids"]
    session.query(Video).delete()
    session.commit()
    sv.run(_args(tmp_path, "--count", "5", "--seed", "9", "--name", "b"), session, None, "key")
    assert sv.load_cohort(tmp_path / "b.json")["youtube_ids"] == first


def test_an_existing_lote_name_is_refused_unless_forced(session, channel, tmp_path, caplog):
    channel([_raw(i) for i in range(10)])
    sv.run(_args(tmp_path, "--count", "3"), session, None, "key")
    with pytest.raises(sv.SyncError, match=r"scripts\.sync_videos\.run.*lote"):
        sv.run(_args(tmp_path, "--count", "3"), session, None, "key")
    assert sv.run(_args(tmp_path, "--count", "3", "--force"), session, None, "key") == 0
    assert "scripts.sync_videos.run" in caplog.text


def test_newest_mode_takes_the_first_new_videos_of_the_channel(session, channel, tmp_path):
    channel([_raw(i) for i in range(10)])
    session.add(Video(youtube_video_id="v000", title="Ya estaba", source="youtube"))
    session.commit()
    sv.run(_args(tmp_path, "--mode", "newest", "--count", "3"), session, None, "key")
    assert sv.load_cohort(tmp_path / "lote.json")["youtube_ids"] == ["v001", "v002", "v003"]


def test_all_mode_brings_every_new_video(session, channel, tmp_path):
    channel([_raw(i) for i in range(25)])
    sv.run(_args(tmp_path, "--mode", "all"), session, None, "key")
    assert len(_ids(session)) == 25


def test_random_mode_has_no_hard_case_composition(session, channel, tmp_path):
    channel(_mixed_pool())
    sv.run(_args(tmp_path, "--mode", "random", "--count", "6", "--seed", "2"), session, None, "key")
    cohort = sv.load_cohort(tmp_path / "lote.json")
    assert len(cohort["youtube_ids"]) == 6 and "edge" not in cohort


def test_no_new_videos_is_reported_and_writes_nothing(session, channel, tmp_path, capsys):
    channel([_raw(1)])
    session.add(Video(youtube_video_id="v001", title="Ya estaba", source="manual"))
    session.commit()
    assert sv.run(_args(tmp_path, "--count", "3"), session, None, "key") == 0
    assert "No hay videos nuevos" in capsys.readouterr().out and not (tmp_path / "lote.json").exists()


def test_a_manual_video_with_the_same_id_is_not_brought_again(session, channel, tmp_path):
    channel([_raw(1), _raw(2)])
    session.add(Video(youtube_video_id="v001", title="Creado a mano", source="manual"))
    session.commit()
    sv.run(_args(tmp_path, "--count", "5"), session, None, "key")
    assert session.scalars(select(Video).where(Video.youtube_video_id == "v001")).one().title == "Creado a mano"


# --- errores -------------------------------------------------------------------------------------------

def test_a_youtube_error_is_a_clear_error_with_the_module(session, monkeypatch, tmp_path):
    def broken(client, key, handle):
        raise sv.YouTubeError("sin cuota")

    monkeypatch.setattr(sv.youtube_client, "get_uploads_playlist_id", broken)
    with pytest.raises(sv.SyncError, match=r"scripts\.sync_videos\.run.*sin cuota"):
        sv.run(_args(tmp_path), session, None, "key")


def test_a_failure_while_saving_rolls_everything_back(session, channel, monkeypatch, tmp_path):
    channel([_raw(i) for i in range(6)])
    calls = {"n": 0}
    real = sv.ingestion.upsert_video

    def flaky(db, raw):
        calls["n"] += 1
        if calls["n"] == 3:
            raise ValueError("fecha rara")
        return real(db, raw)

    monkeypatch.setattr(sv.ingestion, "upsert_video", flaky)
    with pytest.raises(sv.SyncError, match="No se pudieron guardar"):
        sv.run(_args(tmp_path, "--count", "5"), session, None, "key")
    assert _ids(session) == [] and not (tmp_path / "lote.json").exists()


@pytest.mark.parametrize("name", ["", "con espacio", "../fuera", "a/b", "x" * 41])
def test_a_bad_lote_name_is_rejected(name):
    with pytest.raises(sv.SyncError, match="Nombre de lote inválido"):
        sv.cohort_path(name)


def test_load_cohort_errors_name_the_module(tmp_path):
    bad = tmp_path / "mala.json"
    bad.write_text("no es json", encoding="utf-8")
    with pytest.raises(sv.SyncError, match=r"scripts\.sync_videos\.load_cohort"):
        sv.load_cohort(bad)
    bad.write_text(json.dumps({"youtube_ids": "v1"}), encoding="utf-8")
    with pytest.raises(sv.SyncError, match="lista de textos"):
        sv.load_cohort(bad)
    with pytest.raises(sv.SyncError, match="No se pudo leer"):
        sv.load_cohort(tmp_path / "no-existe.json")


def test_main_rejects_nonsense_counts(capsys):
    assert sv.main(["--name", "x", "--count", "0"]) == 1
    assert "--count" in capsys.readouterr().err


# --- periodo (--since / --until): cargar por tandas y dejar 2020–2021 para después --------------------------------

def _years(*years: int) -> list[dict]:
    return [_raw(i, published_at=f"{y}-06-15T12:00:00Z") for i, y in enumerate(years)]


def test_in_period_includes_since_and_excludes_until():
    raw = lambda d: {"published_at": f"{d}T10:00:00Z"}  # noqa: E731
    assert sv.in_period(raw("2022-01-01"), "2022-01-01", "2022-07-01")
    assert sv.in_period(raw("2022-06-30"), "2022-01-01", "2022-07-01")
    assert not sv.in_period(raw("2022-07-01"), "2022-01-01", "2022-07-01")
    assert not sv.in_period(raw("2021-12-31"), "2022-01-01", None)
    assert sv.in_period(raw("2030-01-01"), "2022-01-01", None) and sv.in_period(raw("1999-01-01"), None, "2022-01-01")


def test_in_period_without_publication_date_is_out_only_when_a_period_is_given():
    assert sv.in_period({"published_at": None}, None, None)
    assert not sv.in_period({"published_at": None}, "2022-01-01", None)


def test_since_leaves_out_the_older_videos_and_they_stay_available_for_later(session, channel, tmp_path):
    channel(_years(2026, 2022, 2021, 2020))
    assert sv.run(_args(tmp_path, "--mode", "all", "--since", "2022-01-01"), session, None, "key") == 0
    assert _ids(session) == ["v000", "v001"]
    # Después se agregan los de 2020–2021 con otro lote: lo ya cargado no se repite.
    sv.run(_args(tmp_path, "--mode", "all", "--name", "viejos", "--until", "2022-01-01"), session, None, "key")
    assert _ids(session) == ["v000", "v001", "v002", "v003"]


def test_a_half_year_period_takes_only_that_half_and_is_saved_in_the_cohort(session, channel, tmp_path):
    channel([_raw(1, published_at="2022-03-01T00:00:00Z"), _raw(2, published_at="2022-09-01T00:00:00Z")])
    sv.run(_args(tmp_path, "--mode", "all", "--since", "2022-01-01", "--until", "2022-07-01"), session, None, "key")
    cohort = sv.load_cohort(tmp_path / "lote.json")
    assert cohort["youtube_ids"] == ["v001"] and cohort["since"] == "2022-01-01" and cohort["until"] == "2022-07-01"


def test_a_period_with_nothing_is_reported_and_writes_nothing(session, channel, tmp_path, capsys):
    channel(_years(2020, 2021))
    assert sv.run(_args(tmp_path, "--mode", "all", "--since", "2022-01-01"), session, None, "key") == 0
    assert "No hay videos nuevos en ese periodo" in capsys.readouterr().out and not (tmp_path / "lote.json").exists()


def test_a_period_works_with_the_random_modes_too(session, channel, tmp_path):
    channel(_years(*([2021] * 10 + [2023] * 10)))
    sv.run(_args(tmp_path, "--mode", "random", "--count", "5", "--seed", "1", "--since", "2022-01-01"), session, None, "key")
    assert all(int(i[1:]) >= 10 for i in _ids(session)) and len(_ids(session)) == 5


@pytest.mark.parametrize("bad", ["2022", "01-01-2022", "2022-13-01", "ayer"])
def test_a_bad_date_is_a_clear_error_with_the_module(session, channel, tmp_path, bad):
    channel(_years(2023))
    with pytest.raises(sv.SyncError, match=r"parse_date.*--since"):
        sv.run(_args(tmp_path, "--mode", "all", "--since", bad), session, None, "key")
