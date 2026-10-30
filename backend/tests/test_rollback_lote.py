"""Pruebas de `scripts/rollback_lote`: deshacer un lote quita lo PENDIENTE y respeta todo lo que una persona revisó."""
import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.models.catalogs import Program
from app.models.contact import Contact
from app.models.guest import Guest
from app.models.ingestion import StagingContactCandidate, StagingGuestCandidate, StagingVideoSuggestion
from app.models.participation import Participation
from app.models.video import Video
from scripts import rollback_lote as rb
from scripts.sync_videos import SyncError

NOW = datetime(2026, 10, 30, tzinfo=timezone.utc)


def _video(session, yt, **kwargs) -> Video:
    video = Video(youtube_video_id=yt, title=f"Video {yt}", source="youtube", last_ingested_at=NOW, **kwargs)
    session.add(video)
    session.flush()
    return video


def _guest_candidate(session, video, name, status="pending", **kw):
    session.add(StagingGuestCandidate(
        video_id=video.id, extracted_name=name, found_in_title=True, found_in_description=False, raw_confidence=0.7,
        adjusted_confidence=0.7, evidence=name, extraction_method="llm", status=status, **kw,
    ))


def _contact_candidate(session, video, value, status="pending"):
    session.add(StagingContactCandidate(
        video_id=video.id, type_hint="instagram", value=value, raw_confidence=0.7, extraction_method="regex", status=status,
    ))


@pytest.fixture()
def lote(session):
    """a: solo pendientes (se puede deshacer del todo). b: ya tiene un invitado aceptado y su participación.
    c: sin candidatos revisados pero con programa asignado. d: un video que NO es del lote."""
    program = Program(name="Serie")
    session.add(program)
    a, b, c, d = _video(session, "a"), _video(session, "b"), _video(session, "c"), _video(session, "d")
    c.program_id = program.id
    ana = Guest(full_name="Ana Pérez")
    session.add(ana)
    session.flush()
    session.add(Participation(guest_id=ana.id, video_id=b.id))
    session.add(Contact(guest_id=ana.id, contact_type_id=_contact_type(session), value="@ana", video_id=b.id))
    _guest_candidate(session, a, "Pendiente A1")
    _guest_candidate(session, a, "Pendiente A2")
    _contact_candidate(session, a, "@pendiente_a")
    session.add(StagingVideoSuggestion(video_id=a.id, program_name="Serie", status="pending"))
    _guest_candidate(session, b, "Ana Pérez", "accepted", linked_guest_id=ana.id)
    _guest_candidate(session, b, "Ruido", "rejected")
    _guest_candidate(session, b, "Pendiente B", "pending")
    _contact_candidate(session, b, "@ana", "accepted")
    session.add(StagingVideoSuggestion(video_id=b.id, program_name="Serie", status="accepted"))
    _guest_candidate(session, c, "Pendiente C")
    _guest_candidate(session, d, "Pendiente D (fuera del lote)")
    b.guest_status = "has_guests"
    a.possible_duplicate_of_video_id = d.id
    session.commit()
    return ["a", "b", "c", "missing"]


def _contact_type(session) -> int:
    from app.models.catalogs import ContactType
    ct = ContactType(name="Instagram")
    session.add(ct)
    session.flush()
    return ct.id


def _count(session, model) -> int:
    return len(session.scalars(select(model)).all())


# --- plan -----------------------------------------------------------------------------------------

def test_the_plan_counts_only_pending_work_and_splits_the_videos(session, lote):
    plan = rb.build_plan(session, lote)
    assert plan.videos == 3 and plan.missing == ["missing"]
    assert (plan.pending_guests, plan.pending_contacts, plan.pending_suggestions) == (4, 1, 1)
    by_id = {v.youtube_video_id: v.id for v in session.scalars(select(Video))}
    assert plan.videos_with_reviewed_work == [by_id["b"], by_id["c"]]
    assert plan.reset_ids == plan.deletable_ids == [by_id["a"]]


def test_a_video_with_a_program_a_type_or_a_borough_counts_as_reviewed(session):
    program = Program(name="Serie")
    session.add(program)
    video = _video(session, "x")
    video.program_id = program.id
    session.commit()
    assert rb.has_reviewed_work(session, video) is True


def test_an_empty_cohort_makes_an_empty_plan(session):
    plan = rb.build_plan(session, ["nada"])
    assert plan.videos == 0 and plan.video_ids == [] and plan.missing == ["nada"]


# --- aplicar ------------------------------------------------------------------------------------------

def test_apply_removes_pending_candidates_and_keeps_everything_reviewed(session, lote):
    rb.apply_plan(session, rb.build_plan(session, lote))

    names = sorted(c.extracted_name for c in session.scalars(select(StagingGuestCandidate)))
    assert names == ["Ana Pérez", "Pendiente D (fuera del lote)", "Ruido"]    # el pendiente de d no se toca
    assert [c.value for c in session.scalars(select(StagingContactCandidate))] == ["@ana"]
    assert [s.status for s in session.scalars(select(StagingVideoSuggestion))] == ["accepted"]
    assert _count(session, Guest) == 1 and _count(session, Participation) == 1 and _count(session, Contact) == 1


def test_apply_resets_untouched_videos_so_they_can_be_analyzed_again(session, lote):
    rb.apply_plan(session, rb.build_plan(session, lote))
    videos = {v.youtube_video_id: v for v in session.scalars(select(Video))}
    assert videos["a"].last_ingested_at is None and videos["a"].possible_duplicate_of_video_id is None
    assert videos["b"].last_ingested_at is not None and videos["c"].last_ingested_at is not None
    assert videos["d"].last_ingested_at is not None


def test_apply_without_delete_videos_keeps_every_video(session, lote):
    rb.apply_plan(session, rb.build_plan(session, lote))
    assert _count(session, Video) == 4


def test_delete_videos_removes_only_the_ones_without_human_work(session, lote):
    rb.apply_plan(session, rb.build_plan(session, lote), delete_videos=True)
    assert sorted(v.youtube_video_id for v in session.scalars(select(Video))) == ["b", "c", "d"]
    assert _count(session, Participation) == 1 and _count(session, Guest) == 1


def test_applying_twice_is_harmless(session, lote):
    rb.apply_plan(session, rb.build_plan(session, lote))
    plan = rb.build_plan(session, lote)
    assert (plan.pending_guests, plan.pending_contacts, plan.pending_suggestions) == (0, 0, 0)  # ya no queda nada
    rb.apply_plan(session, plan)
    assert _count(session, Video) == 4


def test_a_failure_rolls_everything_back(session, lote, monkeypatch, caplog):
    plan = rb.build_plan(session, lote)
    before = _count(session, StagingGuestCandidate)

    real_commit = session.commit

    def broken_commit():
        raise RuntimeError("disco lleno")

    monkeypatch.setattr(session, "commit", broken_commit)
    with pytest.raises(SyncError, match=r"scripts\.rollback_lote\.apply_plan.*disco lleno"):
        rb.apply_plan(session, plan, delete_videos=True)
    monkeypatch.setattr(session, "commit", real_commit)
    assert _count(session, StagingGuestCandidate) == before and _count(session, Video) == 4
    assert "scripts.rollback_lote.apply_plan" in caplog.text


# --- línea de comandos ----------------------------------------------------------------------------------

def _cohort_file(tmp_path, ids):
    (tmp_path / "lote.json").write_text(json.dumps({"name": "lote", "youtube_ids": ids}), encoding="utf-8")


def _use_session(monkeypatch, session):
    monkeypatch.setattr(rb, "make_engine", lambda: None)
    monkeypatch.setattr(rb, "make_session_factory", lambda engine: (lambda: session))


def test_main_without_apply_only_shows_and_changes_nothing(session, lote, tmp_path, monkeypatch, capsys):
    _cohort_file(tmp_path, lote)
    _use_session(monkeypatch, session)
    assert rb.main(["--name", "lote", "--lotes-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "SIMULACIÓN" in out and "4 candidatos de invitado" in out
    assert _count(session, StagingGuestCandidate) == 7      # nada cambió


def test_main_apply_changes_the_database(session, lote, tmp_path, monkeypatch, capsys):
    _cohort_file(tmp_path, lote)
    _use_session(monkeypatch, session)
    assert rb.main(["--name", "lote", "--lotes-dir", str(tmp_path), "--apply"]) == 0
    assert "Listo" in capsys.readouterr().out and _count(session, StagingGuestCandidate) == 3


def test_main_validates_its_arguments(capsys, tmp_path):
    assert rb.main([]) == 1
    assert rb.main(["--name", "x", "--delete-videos"]) == 1
    assert "--delete-videos solo se usa junto con --apply" in capsys.readouterr().err
    assert rb.main(["--name", "no-existe", "--lotes-dir", str(tmp_path)]) == 1
    assert "No se pudo leer la cohorte" in capsys.readouterr().err
