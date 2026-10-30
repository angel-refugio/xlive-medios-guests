"""Pruebas de la búsqueda de invitados revisados (Fase 4, paso 1): filtros, acentos, copias
de duplicados, contactos (solo conteo), paginación y el relleno de `normalized_name`."""
import importlib.util
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from app.models.catalogs import Borough, ContactType, GuestCategory, Program, VideoType
from app.models.contact import Contact
from app.models.guest import Guest
from app.models.participation import Participation
from app.models.video import Video
from app.services.search import SearchInputError, search_guests


def _video(session, yt, title="Video", **kwargs) -> Video:
    video = Video(youtube_video_id=yt, title=title, source="youtube", **kwargs)
    session.add(video)
    session.flush()
    return video


def _guest(session, name, videos=(), **kwargs) -> Guest:
    guest = Guest(full_name=name, **kwargs)
    session.add(guest)
    session.flush()
    for video in videos:
        session.add(Participation(guest_id=guest.id, video_id=video.id))
    session.flush()
    return guest


def _names(result) -> list[str]:
    return [item["full_name"] for item in result[0]]


# --- normalized_name -------------------------------------------------------------------

def test_normalized_name_is_filled_on_create_and_rename(session):
    guest = Guest(full_name="  José   PÉREZ ")
    session.add(guest)
    session.commit()
    assert guest.normalized_name == "jose perez"

    guest.full_name = "Álvaro Núñez"
    session.commit()
    assert guest.normalized_name == "alvaro nunez"


def test_migration_normalize_matches_the_app_function():
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0011_guest_normalized_name.py"
    spec = importlib.util.spec_from_file_location("migration_0011", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    from app.services.catalogs import normalize_name

    for name in ["José PÉREZ", "  Ñandú   Ruiz ", "ÜBER", "sin acentos"]:
        assert module._normalize(name) == normalize_name(name)


# --- texto libre -----------------------------------------------------------------------

def test_text_ignores_case_and_accents(session):
    _guest(session, "María López")
    _guest(session, "Pedro Gómez")
    session.commit()

    assert _names(search_guests(session, q="maria lopez")) == ["María López"]
    assert _names(search_guests(session, q="LÓPEZ")) == ["María López"]
    assert _names(search_guests(session, q="  gomez ")) == ["Pedro Gómez"]


def test_text_matches_video_title_and_wildcards_are_literal(session):
    video = _video(session, "v1", "Entrevista con el 100% real")
    other = _video(session, "v2", "Otro programa")
    _guest(session, "Ana", [video])
    _guest(session, "Beto", [other])
    session.commit()

    assert _names(search_guests(session, q="entrevista")) == ["Ana"]
    assert _names(search_guests(session, q="100%")) == ["Ana"]
    assert _names(search_guests(session, q="%")) == ["Ana"]  # solo el título con un % literal
    assert _names(search_guests(session, q="_")) == []


def test_empty_text_returns_everyone_sorted_by_name(session):
    _guest(session, "Zoe")
    _guest(session, "Ángel")
    _guest(session, "Beto")
    session.commit()

    assert _names(search_guests(session, q="   ")) == ["Ángel", "Beto", "Zoe"]


# --- talento, edad y alcaldía ------------------------------------------------------------

def test_category_filter_matches_any_of_several(session):
    singer, actor, dancer = (GuestCategory(name=n) for n in ("Cantante", "Actor", "Bailarín"))
    session.add_all([singer, actor, dancer])
    _guest(session, "Cantante Uno", categories=[singer])
    _guest(session, "Actor Uno", categories=[actor])
    _guest(session, "Bailarín Uno", categories=[dancer])
    _guest(session, "Sin talento")
    session.commit()

    assert _names(search_guests(session, category_ids=[singer.id])) == ["Cantante Uno"]
    assert _names(search_guests(session, category_ids=[singer.id, actor.id])) == [
        "Actor Uno", "Cantante Uno",
    ]


def test_age_range_open_and_closed_and_reversed(session):
    for name, age in [("Joven", 20), ("Medio", 35), ("Mayor", 60)]:
        _guest(session, name, approx_age=age)
    _guest(session, "Sin edad")
    session.commit()

    assert _names(search_guests(session, age_min=30, age_max=40)) == ["Medio"]
    assert _names(search_guests(session, age_min=35)) == ["Mayor", "Medio"]
    assert _names(search_guests(session, age_max=35)) == ["Joven", "Medio"]
    with pytest.raises(SearchInputError):
        search_guests(session, age_min=50, age_max=10)


def test_guest_borough_filter(session):
    coyoacan, tlalpan = Borough(name="Coyoacán"), Borough(name="Tlalpan")
    session.add_all([coyoacan, tlalpan])
    session.flush()
    _guest(session, "De Coyoacán", borough_id=coyoacan.id)
    _guest(session, "De Tlalpan", borough_id=tlalpan.id)
    session.commit()

    assert _names(search_guests(session, borough_id=coyoacan.id)) == ["De Coyoacán"]


# --- filtros del video -----------------------------------------------------------------

def test_program_filter_and_only_matching_participations_are_returned(session):
    uno, dos = Program(name="Programa Uno"), Program(name="Programa Dos")
    session.add_all([uno, dos])
    session.flush()
    v_uno = _video(session, "v1", "En uno", program_id=uno.id)
    v_dos = _video(session, "v2", "En dos", program_id=dos.id)
    _guest(session, "En ambos", [v_uno, v_dos])
    _guest(session, "Solo dos", [v_dos])
    session.commit()

    items, total = search_guests(session, program_ids=[uno.id])
    assert total == 1
    assert items[0]["full_name"] == "En ambos"
    assert [p["title"] for p in items[0]["participations"]] == ["En uno"]
    assert items[0]["participations"][0]["program"] == "Programa Uno"

    assert _names(search_guests(session, program_ids=[uno.id, dos.id])) == ["En ambos", "Solo dos"]


def test_video_filters_apply_to_the_same_participation(session):
    program = Program(name="Programa")
    interview, event = VideoType(name="Entrevista"), VideoType(name="Evento")
    session.add_all([program, interview, event])
    session.flush()
    # Un video del programa pero de otro tipo, y otro del tipo pero de otro programa:
    # ninguno cumple las dos condiciones a la vez.
    _guest(session, "Mezclado", [
        _video(session, "v1", program_id=program.id, video_type_id=event.id),
        _video(session, "v2", video_type_id=interview.id),
    ])
    _guest(session, "Completo", [_video(session, "v3", program_id=program.id, video_type_id=interview.id)])
    session.commit()

    result = search_guests(session, program_ids=[program.id], video_type_ids=[interview.id])
    assert _names(result) == ["Completo"]


def test_event_borough_and_video_id_filters(session):
    borough = Borough(name="Iztapalapa")
    session.add(borough)
    session.flush()
    v1 = _video(session, "v1", event_borough_id=borough.id)
    v2 = _video(session, "v2")
    _guest(session, "En evento", [v1])
    _guest(session, "En otro", [v2])
    session.commit()

    assert _names(search_guests(session, event_borough_ids=[borough.id])) == ["En evento"]
    assert _names(search_guests(session, video_id=v2.id)) == ["En otro"]


def test_published_date_range_is_inclusive_and_skips_undated_videos(session):
    old = _video(session, "v1", published_at=datetime(2023, 1, 10, 12, tzinfo=timezone.utc))
    mid = _video(session, "v2", published_at=datetime(2024, 3, 15, 23, 30, tzinfo=timezone.utc))
    new = _video(session, "v3", published_at=datetime(2025, 6, 1, tzinfo=timezone.utc))
    undated = _video(session, "v4")
    for name, video in [("Viejo", old), ("Medio", mid), ("Nuevo", new), ("Sin fecha", undated)]:
        _guest(session, name, [video])
    session.commit()

    assert _names(search_guests(session, published_from=date(2024, 1, 1), published_to=date(2024, 3, 15))) == ["Medio"]
    assert _names(search_guests(session, published_from=date(2024, 1, 1))) == ["Medio", "Nuevo"]
    assert _names(search_guests(session, published_to=date(2023, 12, 31))) == ["Viejo"]
    with pytest.raises(SearchInputError):
        search_guests(session, published_from=date(2025, 1, 2), published_to=date(2025, 1, 1))


def test_video_filter_excludes_guests_without_participations(session):
    program = Program(name="Programa")
    session.add(program)
    session.flush()
    _guest(session, "Sin participaciones")
    _guest(session, "Con programa", [_video(session, "v1", program_id=program.id)])
    session.commit()

    assert _names(search_guests(session)) == ["Con programa", "Sin participaciones"]
    assert _names(search_guests(session, program_ids=[program.id])) == ["Con programa"]


# --- contactos (solo conteo y tipos) -----------------------------------------------------

def _contact(session, guest, type_, value, status="validated"):
    session.add(Contact(guest_id=guest.id, contact_type_id=type_.id, value=value, status=status))
    session.flush()


def test_has_contacts_filter_ignores_rejected_ones(session):
    instagram, phone = ContactType(name="Instagram"), ContactType(name="Celular")
    session.add_all([instagram, phone])
    session.flush()
    con = _guest(session, "Con contacto")
    rechazado = _guest(session, "Solo rechazado")
    _guest(session, "Sin contacto")
    _contact(session, con, instagram, "@con")
    _contact(session, rechazado, phone, "5512345678", status="rejected")
    session.commit()

    assert _names(search_guests(session, has_contacts=True)) == ["Con contacto"]
    assert _names(search_guests(session, has_contacts=False)) == ["Sin contacto", "Solo rechazado"]
    assert _names(search_guests(session, contact_type_ids=[instagram.id])) == ["Con contacto"]
    assert _names(search_guests(session, contact_type_ids=[phone.id])) == []


def test_result_has_contact_count_and_types_but_never_values(session):
    instagram, phone = ContactType(name="Instagram"), ContactType(name="Celular")
    session.add_all([instagram, phone])
    session.flush()
    guest = _guest(session, "Ana")
    _contact(session, guest, instagram, "@ana_secreta")
    _contact(session, guest, instagram, "@ana_otra")
    _contact(session, guest, phone, "5598765432")
    session.commit()

    item = search_guests(session)[0][0]
    assert item["contact_count"] == 3
    assert item["contact_types"] == ["Celular", "Instagram"]
    assert "@ana_secreta" not in repr(item)
    assert "5598765432" not in repr(item)


# --- copias de duplicados ----------------------------------------------------------------

def test_copies_of_duplicates_are_hidden_from_participations(session):
    original = _video(session, "v1", "Entrevista")
    copy = _video(session, "v2", "Entrevista 📱", possible_duplicate_of_video_id=original.id)
    _guest(session, "En ambos", [original, copy])
    _guest(session, "Solo en la copia", [copy])
    session.commit()

    items, total = search_guests(session)
    by_name = {i["full_name"]: i for i in items}
    assert total == 2
    assert [p["title"] for p in by_name["En ambos"]["participations"]] == ["Entrevista"]
    assert by_name["Solo en la copia"]["participations"] == []
    # con un filtro de video, la copia no cuenta como coincidencia
    assert _names(search_guests(session, video_id=copy.id)) == []
    assert _names(search_guests(session, q="📱")) == []


# --- combinación, orden y paginación ----------------------------------------------------

def test_filters_combine_with_and(session):
    singer = GuestCategory(name="Cantante")
    program = Program(name="Programa")
    session.add_all([singer, program])
    session.flush()
    video = _video(session, "v1", program_id=program.id)
    _guest(session, "Ana Cantante", [video], categories=[singer], approx_age=30)
    _guest(session, "Ana Mayor", [video], categories=[singer], approx_age=70)
    _guest(session, "Beto Cantante", [video], categories=[singer], approx_age=30)
    session.commit()

    result = search_guests(
        session, q="ana", category_ids=[singer.id], program_ids=[program.id], age_max=40
    )
    assert _names(result) == ["Ana Cantante"]


def test_participations_are_newest_first_with_undated_last(session):
    old = _video(session, "v1", "Viejo", published_at=datetime(2023, 1, 1, tzinfo=timezone.utc))
    new = _video(session, "v2", "Nuevo", published_at=datetime(2025, 1, 1, tzinfo=timezone.utc))
    undated = _video(session, "v3", "Sin fecha")
    _guest(session, "Ana", [old, undated, new])
    session.commit()

    item = search_guests(session)[0][0]
    assert [p["title"] for p in item["participations"]] == ["Nuevo", "Viejo", "Sin fecha"]
    assert item["participations"][0]["youtube_video_id"] == "v2"


def test_pagination_returns_total_and_clamps_page_size(session):
    for i in range(25):
        _guest(session, f"Invitado {i:02d}")
    session.commit()

    page1, total = search_guests(session, page=1, page_size=10)
    page3, _ = search_guests(session, page=3, page_size=10)
    assert total == 25
    assert len(page1) == 10 and page1[0]["full_name"] == "Invitado 00"
    assert [i["full_name"] for i in page3] == [f"Invitado {n:02d}" for n in range(20, 25)]
    assert len(search_guests(session, page=1, page_size=1000)[0]) == 25  # tope 100, hay 25
    assert search_guests(session, page=0, page_size=0)[1] == 25  # se corrigen a página 1, tamaño 1


def test_result_shape_for_a_guest_with_everything(session):
    singer = GuestCategory(name="Cantante")
    borough = Borough(name="Coyoacán")
    session.add_all([singer, borough])
    session.flush()
    guest = _guest(session, "Ana", categories=[singer], approx_age=33, borough_id=borough.id)
    session.commit()

    item = search_guests(session)[0][0]
    assert item == {
        "id": guest.id, "full_name": "Ana", "status": "reviewed",
        "categories": [{"id": singer.id, "name": "Cantante"}], "approx_age": 33,
        "borough": {"id": borough.id, "name": "Coyoacán"},
        "contact_count": 0, "contact_types": [], "participations": [],
        "last_participation_at": None, "months_since_last": None, "recontact_level": None,
    }


# --- texto libre: también descripción y #hashtags -------------------------------------------

def test_text_also_matches_video_description_and_hashtags(session):
    rap = _video(session, "v1", "Entrevista", description="Hoy platicamos de rap\n#RapMexicano #V2HTV")
    cocina = _video(session, "v2", "Otra entrevista", description="Recetas de la abuela #Cocina")
    sin_descripcion = _video(session, "v3", "Sin descripción", description=None)
    _guest(session, "Ana", [rap])
    _guest(session, "Beto", [cocina])
    _guest(session, "Carla", [sin_descripcion])
    session.commit()

    assert _names(search_guests(session, q="#rapmexicano")) == ["Ana"]
    assert _names(search_guests(session, q="rap")) == ["Ana"]
    assert _names(search_guests(session, q="V2HTV")) == ["Ana"]
    assert _names(search_guests(session, q="ABUELA")) == ["Beto"]
    assert _names(search_guests(session, q="#")) == ["Ana", "Beto"]  # el # es un carácter más
    assert _names(search_guests(session, q="entrevista")) == ["Ana", "Beto"]  # título
    assert _names(search_guests(session, q="nada de esto")) == []


def test_description_of_a_duplicate_copy_does_not_count(session):
    original = _video(session, "v1", "Entrevista", description="sin hashtag")
    copy = _video(session, "v2", "Entrevista 📱", description="#SoloEnLaCopia",
                  possible_duplicate_of_video_id=original.id)
    _guest(session, "Ana", [copy])
    session.commit()

    assert _names(search_guests(session, q="#SoloEnLaCopia")) == []
