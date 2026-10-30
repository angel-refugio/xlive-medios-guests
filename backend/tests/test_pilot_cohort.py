"""Pruebas de `--only-new` y `--cohort` en `run_claude_pilot`: la extracción del lote toma solo los videos
nuevos (o la cohorte), nunca los ya analizados, y se reanuda sin repetir llamadas a Claude."""
import json
from datetime import datetime, timezone

from app.models.video import Video
from scripts import run_claude_pilot as pilot
from tests.test_run_claude_pilot import FakeClaude, _args, _claude_en_el_path  # noqa: F401

NOW = datetime(2026, 10, 30, tzinfo=timezone.utc)


def _videos(session):
    """Dos ya analizados (con `last_ingested_at`), tres nuevos y uno creado a mano."""
    session.add_all([
        Video(youtube_video_id="old1", title="Serie: Viejo uno", source="youtube", last_ingested_at=NOW),
        Video(youtube_video_id="old2", title="Serie: Viejo dos", source="youtube", last_ingested_at=NOW),
        Video(youtube_video_id="new1", title="Otra: Nuevo uno", description="d", source="youtube"),
        Video(youtube_video_id="new2", title="Otra: Nuevo dos", description="d", source="youtube"),
        Video(youtube_video_id="new3", title="Otra: Nuevo tres", source="youtube"),
        Video(youtube_video_id="man1", title="Creado a mano", source="manual"),
    ])
    session.commit()


def _use_session(monkeypatch, session, tmp_path):
    monkeypatch.setattr(pilot, "DATA_DIR", tmp_path)
    monkeypatch.setattr(pilot, "make_engine", lambda: None)
    monkeypatch.setattr(pilot, "make_session_factory", lambda engine: (lambda: session))


def _cohort(tmp_path, ids, name="lote.json"):
    path = tmp_path / name
    path.write_text(json.dumps({"name": "lote", "youtube_ids": ids}), encoding="utf-8")
    return path


def _processed(tmp_path, version="v3"):
    saved = [json.loads(p.read_text(encoding="utf-8")) for p in (tmp_path / "pilot").glob("batch_*.json")]
    return sorted(i for s in saved for i in s["video_ids"])


# --- load_db_videos -------------------------------------------------------------------------------

def test_without_filters_every_youtube_video_comes_in_id_order(tmp_path, session):
    _videos(session)
    assert list(pilot.load_db_videos(session, tmp_path / "vacia")) == ["old1", "old2", "new1", "new2", "new3"]


def test_only_new_leaves_out_the_videos_that_were_already_ingested(tmp_path, session):
    _videos(session)
    assert list(pilot.load_db_videos(session, tmp_path / "vacia", only_new=True)) == ["new1", "new2", "new3"]


def test_only_ids_restricts_to_the_cohort_even_if_it_has_old_videos(tmp_path, session):
    _videos(session)
    found = pilot.load_db_videos(session, tmp_path / "vacia", only_ids={"old2", "new3", "no-esta-en-la-bd"})
    assert list(found) == ["old2", "new3"]


def test_only_new_and_cohort_combine(tmp_path, session):
    _videos(session)
    found = pilot.load_db_videos(session, tmp_path / "vacia", only_new=True, only_ids={"old1", "new2"})
    assert list(found) == ["new2"]


def test_an_empty_cohort_returns_nothing(tmp_path, session):
    _videos(session)
    assert pilot.load_db_videos(session, tmp_path / "vacia", only_ids=set()) == {}


# --- run ---------------------------------------------------------------------------------------------

def test_only_new_processes_just_the_never_analyzed_videos(tmp_path, session, monkeypatch):
    _videos(session)
    _use_session(monkeypatch, session, tmp_path)
    runner = FakeClaude()
    assert pilot.run(_args(tmp_path, "--from-db", "--only-new"), runner) == 0
    assert _processed(tmp_path) == ["new1", "new2", "new3"]


def test_the_cohort_decides_which_videos_go_to_claude(tmp_path, session, monkeypatch):
    _videos(session)
    _use_session(monkeypatch, session, tmp_path)
    cohort = _cohort(tmp_path, ["new2", "old1", "fuera"])
    assert pilot.run(_args(tmp_path, "--from-db", "--cohort", str(cohort)), FakeClaude()) == 0
    assert _processed(tmp_path) == ["new2", "old1"]


def test_limit_applies_after_the_filters(tmp_path, session, monkeypatch):
    _videos(session)
    _use_session(monkeypatch, session, tmp_path)
    assert pilot.run(_args(tmp_path, "--from-db", "--only-new", "--limit", "2"), FakeClaude()) == 0
    assert _processed(tmp_path) == ["new1", "new2"]


def test_a_second_run_continues_with_the_next_ones_and_never_repeats_calls(tmp_path, session, monkeypatch):
    _videos(session)
    _use_session(monkeypatch, session, tmp_path)
    first, second, third = FakeClaude(), FakeClaude(), FakeClaude()
    args = ("--from-db", "--only-new", "--limit", "2")
    assert pilot.run(_args(tmp_path, *args), first) == 0
    assert pilot.run(_args(tmp_path, *args), second) == 0     # el siguiente video que falta
    assert _processed(tmp_path) == ["new1", "new2", "new3"]
    assert pilot.run(_args(tmp_path, *args), third) == 0      # ya no queda nada
    assert third.calls == 0


def test_a_cohort_of_unknown_videos_says_there_is_nothing_to_do(tmp_path, session, monkeypatch, capsys):
    _videos(session)
    _use_session(monkeypatch, session, tmp_path)
    runner = FakeClaude()
    assert pilot.run(_args(tmp_path, "--from-db", "--cohort", str(_cohort(tmp_path, ["x1"]))), runner) == 0
    assert runner.calls == 0 and "No hay videos en la BD sin analizar" in capsys.readouterr().out


# --- errores -------------------------------------------------------------------------------------------

def test_only_new_and_cohort_need_from_db(tmp_path, capsys):
    for flag in (["--only-new"], ["--cohort", str(_cohort(tmp_path, ["a"]))]):
        runner = FakeClaude()
        assert pilot.run(_args(tmp_path, *flag), runner) == 1
        assert "solo funcionan junto con --from-db" in capsys.readouterr().err
        assert runner.calls == 0


def test_a_broken_cohort_file_is_a_clear_error_and_never_calls_claude(tmp_path, session, monkeypatch, capsys):
    _videos(session)
    _use_session(monkeypatch, session, tmp_path)
    bad = tmp_path / "mala.json"
    bad.write_text("no es json", encoding="utf-8")
    runner = FakeClaude()
    assert pilot.run(_args(tmp_path, "--from-db", "--cohort", str(bad)), runner) == 1
    assert "scripts.sync_videos.load_cohort" in capsys.readouterr().err and runner.calls == 0


def test_a_missing_cohort_file_is_a_clear_error(tmp_path, session, monkeypatch, capsys):
    _videos(session)
    _use_session(monkeypatch, session, tmp_path)
    assert pilot.run(_args(tmp_path, "--from-db", "--cohort", str(tmp_path / "nada.json")), FakeClaude()) == 1
    assert "No se pudo leer" in capsys.readouterr().err
