"""Pruebas del reporte del lote (`scripts/lote_report`): mide lo que propuso la IA y lo que decidió quien revisó."""
import json

import pytest

from app.models.catalogs import GuestCategory
from app.models.guest import Guest
from app.models.ingestion import StagingContactCandidate, StagingGuestCandidate, StagingVideoSuggestion
from app.models.participation import Participation
from app.models.video import Video
from scripts import lote_report as lr


def _candidate(session, video, name, status="pending", guest=None, **extra) -> StagingGuestCandidate:
    c = StagingGuestCandidate(
        video_id=video.id, extracted_name=name, found_in_title=True, found_in_description=False, raw_confidence=0.7,
        adjusted_confidence=0.7, evidence=name, extraction_method="llm", status=status,
        linked_guest_id=guest.id if guest else None, **extra,
    )
    session.add(c)
    return c


def _contact(session, video, value, status="pending", **extra):
    session.add(StagingContactCandidate(
        video_id=video.id, type_hint="instagram", value=value, raw_confidence=0.7, extraction_method="regex",
        status=status, **extra,
    ))


@pytest.fixture()
def lote(session):
    """Tres videos: y1 y y2 al azar, y3 un caso difícil. Lo revisado y lo pendiente, con un poco de todo."""
    cantante, actor = GuestCategory(name="Cantante"), GuestCategory(name="Actor")
    session.add_all([cantante, actor])
    y1 = Video(youtube_video_id="y1", title="Serie: Ana y Luis", description="Síguela en @ana_demo", source="youtube",
               guest_status="has_guests")
    y2 = Video(youtube_video_id="y2", title="Serie: Beto", description="Contacto @beto_demo", source="youtube",
               guest_status="has_guests")
    y3 = Video(youtube_video_id="y3", title="Sin descripción", description=None, source="youtube")
    session.add_all([y1, y2, y3])
    session.flush()
    ana = Guest(full_name="Ana Pérez", categories=[cantante])
    luis = Guest(full_name="Luis Soto", categories=[cantante])      # el talento propuesto fue Actor: se cambió
    beto = Guest(full_name="Beto Ruiz")
    nora = Guest(full_name="Nora Díaz")                              # aceptada sin asignarle talento
    session.add_all([ana, luis, beto, nora])
    session.flush()
    for guest, video in ((ana, y1), (luis, y1), (beto, y2), (nora, y2)):
        session.add(Participation(guest_id=guest.id, video_id=video.id))

    _candidate(session, y1, "Ana Pérez", "accepted", ana, category_match="Cantante", category_evidence="Ana, cantante")
    _candidate(session, y1, "Luis Sot", "accepted", luis, category_match="Actor", category_evidence="Luis, actor")
    _candidate(session, y1, "Ruido", "rejected", category_match="Modelo", category_evidence="la modelo")
    _candidate(session, y2, "Nora Díaz", "accepted", nora, category_match="Compositora", category_is_new_suggestion=True,
               category_evidence="compositora")
    _candidate(session, y2, "Pendiente Uno", "pending", category_match="Actor", category_evidence="actor")
    _candidate(session, y3, "Sin Revisar", "pending")
    # Beto no tiene candidato: lo agregó quien revisó a mano.

    session.add_all([
        StagingVideoSuggestion(video_id=y1.id, program_name="Serie", status="accepted"),
        StagingVideoSuggestion(video_id=y2.id, new_program_name="Programa Nuevo", status="pending"),
    ])
    _contact(session, y1, "@ana_demo", "accepted")
    _contact(session, y1, "@inventado_no_esta", "accepted")        # no aparece en el texto del video
    _contact(session, y2, "@beto_demo", "rejected", doubtful=True)
    _contact(session, y2, "@suelto", "pending", guest_candidate_id=None)
    session.commit()
    return {"name": "lote", "youtube_ids": ["y1", "y2", "y3", "falta"],
            "edge": {"y3": "sin_descripcion"}, "random": ["y1", "y2"]}


def _report(session, cohort, **kwargs):
    return lr.build_report(session, cohort, **kwargs)


# --- invitados ---------------------------------------------------------------------------------------

def test_guest_precision_manual_additions_and_renamed_candidates(session, lote):
    g = _report(session, lote)["todos"]["invitados"]
    assert (g["candidatos"], g["aceptados"], g["rechazados"], g["pendientes"]) == (6, 3, 1, 2)
    assert g["precision"] == 0.75                          # 3 aceptados de 4 revisados
    assert g["agregados_a_mano"] == 1 and g["cobertura"] == 0.75   # Beto: 3 de (3 + 1)
    assert g["nombres_corregidos"] == 1                    # "Luis Sot" quedó como "Luis Soto"


def test_missing_videos_are_reported_not_hidden(session, lote):
    report = _report(session, lote)
    assert report["videos_en_la_cohorte"] == 4 and report["videos_en_la_bd"] == 3
    assert report["videos_que_faltan"] == ["falta"]
    assert "AVISO: 1 video(s) de la cohorte no están en la BD" in lr.format_report(report)


# --- programa y contactos ---------------------------------------------------------------------------------

def test_program_suggestions_and_new_programs(session, lote):
    p = _report(session, lote)["todos"]["programa_y_conductores"]
    assert (p["sugerencias"], p["aceptadas"], p["pendientes"]) == (2, 1, 1)
    assert p["con_programa_del_catalogo"] == 1 and p["programas_nuevos_propuestos"] == 1


def test_contacts_count_doubtful_unassigned_and_invented(session, lote):
    c = _report(session, lote)["todos"]["contactos"]
    assert (c["candidatos"], c["aceptados"], c["rechazados"], c["pendientes"]) == (4, 2, 1, 1)
    assert c["dudosos"] == 1 and c["sin_invitado"] == 4
    assert c["aceptados_que_no_estan_en_el_texto"] == 1    # el que no aparece en el texto es un invento


def test_contact_values_never_appear_in_the_printed_report(session, lote):
    text = lr.format_report(_report(session, lote))
    assert "@ana_demo" not in text and "@inventado" not in text and "@beto_demo" not in text


# --- talento --------------------------------------------------------------------------------------------

def test_category_proposals_kept_changed_and_unassigned(session, lote):
    t = _report(session, lote)["todos"]["talento"]
    assert t["propuestas"] == 5 and t["nuevas_fuera_del_catalogo"] == 1 and t["con_evidencia"] == 5
    assert t["pendientes"] == 1 and t["con_candidato_rechazado"] == 1
    assert (t["aceptadas_tal_cual"], t["cambiadas_por_otro_talento"], t["sin_asignar_al_aprobar"]) == (1, 1, 1)
    assert t["tasa_aceptadas"] == pytest.approx(0.3333, abs=1e-4)


def test_a_category_created_at_approval_counts_as_kept(session, lote):
    nora = session.query(Guest).filter_by(full_name="Nora Díaz").one()
    nora.categories = [GuestCategory(name="Compositora")]
    session.commit()
    assert _report(session, lote)["todos"]["talento"]["aceptadas_tal_cual"] == 2


# --- cohortes -----------------------------------------------------------------------------------------------

def test_random_and_hard_cases_are_reported_apart(session, lote):
    report = _report(session, lote)
    assert report["al_azar"]["videos"] == 2 and report["casos_dificiles"]["videos"] == 1
    assert report["casos_dificiles"]["clases"] == {"sin_descripcion": 1}
    assert report["al_azar"]["invitados"]["candidatos"] == 5 and report["casos_dificiles"]["invitados"]["candidatos"] == 1


def test_a_cohort_without_composition_has_no_split(session, lote):
    report = _report(session, {"name": "plano", "youtube_ids": ["y1"]})
    assert "al_azar" not in report and "casos_dificiles" not in report


def test_a_lote_with_nothing_reviewed_has_no_percentages_instead_of_dividing_by_zero(session):
    session.add(Video(youtube_video_id="solo", title="Solo", source="youtube"))
    session.commit()
    g = _report(session, {"name": "vacio", "youtube_ids": ["solo"]})["todos"]
    assert g["invitados"]["precision"] is None and g["invitados"]["cobertura"] is None
    assert g["talento"]["tasa_aceptadas"] is None
    assert "sin datos" in lr.format_report(_report(session, {"name": "vacio", "youtube_ids": ["solo"]}))


# --- revisión y extracción -------------------------------------------------------------------------------------

def test_review_minutes_become_minutes_per_video_and_hours_for_the_channel(session, lote):
    rev = _report(session, lote, review_minutes=45, total_videos=3500)["revision"]
    assert rev["minutos_por_video"] == 15.0 and rev["horas_estimadas_para_el_canal"] == 875.0
    assert "revision" not in _report(session, lote)


def test_extraction_usage_is_read_from_the_saved_batches(session, lote, tmp_path):
    batch = {
        "video_ids": ["y1"], "result": {"instructions_version": "v6", "videos": []},
        "usage": {"input_tokens": 1000, "output_tokens": 200, "cache_creation_tokens": 0, "cache_read_tokens": 0,
                  "reported_cost_usd": 0.5, "calls": 1, "models": ["claude-sonnet-5-5"]},
    }
    (tmp_path / "batch_0001_x.json").write_text(json.dumps(batch), encoding="utf-8")
    usage = _report(session, lote, pilot_dir=tmp_path)["extraccion"]
    assert usage == {"llamadas": 1, "tokens_entrada": 1000, "tokens_salida": 200, "costo_de_referencia_usd": 0.5}
    assert _report(session, lote, pilot_dir=tmp_path / "no-existe")["extraccion"] is None


# --- línea de comandos ------------------------------------------------------------------------------------------

def test_main_needs_exactly_one_way_to_name_the_lote(capsys):
    assert lr.main([]) == 1
    assert lr.main(["--name", "a", "--cohort", "b.json"]) == 1
    assert "--name" in capsys.readouterr().err


def test_main_rejects_non_positive_minutes(capsys):
    assert lr.main(["--name", "a", "--review-minutes", "0"]) == 1
    assert "--review-minutes" in capsys.readouterr().err


def test_main_with_a_missing_cohort_is_a_clear_error(tmp_path, capsys):
    assert lr.main(["--name", "no-existe", "--lotes-dir", str(tmp_path)]) == 1
    assert "No se pudo leer la cohorte" in capsys.readouterr().err


def test_main_prints_and_saves_the_report(session, lote, tmp_path, monkeypatch, capsys):
    (tmp_path / "lote.json").write_text(json.dumps(lote), encoding="utf-8")
    monkeypatch.setattr(lr, "make_engine", lambda: None)
    monkeypatch.setattr(lr, "make_session_factory", lambda engine: (lambda: session))
    out = tmp_path / "reporte.json"
    assert lr.main(["--name", "lote", "--lotes-dir", str(tmp_path), "--review-minutes", "30", "--out", str(out)]) == 0
    printed = capsys.readouterr().out
    assert "Lote lote: 3 de 4 videos en la BD" in printed and "Revisión: 10.0 min por video" in printed
    assert json.loads(out.read_text(encoding="utf-8"))["todos"]["invitados"]["aceptados"] == 3
