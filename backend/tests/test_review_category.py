"""Pruebas del talento al aprobar un invitado en Staging Review: se muestra lo que propone la IA y quien
revisa asigna una categoría del catálogo o crea una nueva. Siempre se AGREGA: nunca reemplaza las que ya tiene."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.catalogs import GuestCategory
from app.models.guest import Guest
from app.models.ingestion import StagingGuestCandidate
from tests.test_staging_review import _resolve, _seed_video


def _categories(engine, **names) -> dict[str, int]:
    with Session(engine) as s:
        rows = [GuestCategory(name=n, is_active=active) for n, active in names.items()]
        s.add_all(rows)
        s.commit()
        return {r.name: r.id for r in rows}


def _guest_categories(engine, name) -> set[str]:
    with Session(engine) as s:
        guest = s.scalars(select(Guest).where(Guest.full_name == name)).one()
        return {c.name for c in guest.categories}


def _catalog_names(engine) -> list[str]:
    with Session(engine) as s:
        return sorted(s.scalars(select(GuestCategory.name)))


def _status(engine, candidate_id) -> str:
    with Session(engine) as s:
        return s.get(StagingGuestCandidate, candidate_id).status


# --- lo que propone la IA llega a la tarjeta ------------------------------------------------------

def test_the_review_list_shows_the_proposed_category_and_its_evidence(api_client, api_engine):
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])
    with Session(api_engine) as s:
        candidate = s.get(StagingGuestCandidate, candidate_id)
        candidate.category_match = "Cantante"
        candidate.category_is_new_suggestion = False
        candidate.category_evidence = "Ana, cantante de Iztapalapa"
        s.commit()

    guest = api_client.get("/staging/review/videos").json()["items"][0]["guest_candidates"][0]
    assert guest["category_match"] == "Cantante" and guest["category_is_new_suggestion"] is False
    assert guest["category_evidence"] == "Ana, cantante de Iztapalapa"


def test_a_candidate_without_a_proposal_has_no_evidence(api_client, api_engine):
    _seed_video(api_engine, guests=[("Ana", 0.9)])
    guest = api_client.get("/staging/review/videos").json()["items"][0]["guest_candidates"][0]
    assert guest["category_match"] is None and guest["category_evidence"] is None


# --- asignar al aprobar ------------------------------------------------------------------------------

def test_a_catalog_category_is_assigned_to_the_new_guest(api_client, api_engine):
    ids = _categories(api_engine, Cantante=True)
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])

    response = _resolve(api_client, video_id, guests=[{"candidate_id": candidate_id, "category_id": ids["Cantante"]}])
    assert response.status_code == 200
    assert _guest_categories(api_engine, "Ana") == {"Cantante"}


def test_the_category_is_added_to_an_existing_guest_without_removing_the_others(api_client, api_engine):
    ids = _categories(api_engine, Cantante=True, Actor=True)
    with Session(api_engine) as s:
        actor = s.get(GuestCategory, ids["Actor"])
        s.add(Guest(full_name="Ana", categories=[actor]))
        s.commit()
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])

    assert _resolve(api_client, video_id, guests=[{"candidate_id": candidate_id, "category_id": ids["Cantante"]}]).status_code == 200
    assert _guest_categories(api_engine, "Ana") == {"Actor", "Cantante"}


def test_the_category_is_added_when_linking_by_existing_guest_id(api_client, api_engine):
    ids = _categories(api_engine, Cantante=True)
    with Session(api_engine) as s:
        guest = Guest(full_name="Ana Gómez")
        s.add(guest)
        s.commit()
        guest_id = guest.id
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])

    response = _resolve(api_client, video_id, guests=[
        {"candidate_id": candidate_id, "existing_guest_id": guest_id, "category_id": ids["Cantante"]},
    ])
    assert response.status_code == 200 and _guest_categories(api_engine, "Ana Gómez") == {"Cantante"}


def test_a_new_category_is_created_and_assigned(api_client, api_engine):
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])
    assert _resolve(api_client, video_id, guests=[{"candidate_id": candidate_id, "new_category": "Compositora"}]).status_code == 200
    assert _catalog_names(api_engine) == ["Compositora"]
    assert _guest_categories(api_engine, "Ana") == {"Compositora"}


def test_a_new_category_that_already_exists_is_reused_not_duplicated(api_client, api_engine):
    _categories(api_engine, Cantante=True)
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])
    assert _resolve(api_client, video_id, guests=[{"candidate_id": candidate_id, "new_category": "  cantante "}]).status_code == 200
    assert _catalog_names(api_engine) == ["Cantante"]
    assert _guest_categories(api_engine, "Ana") == {"Cantante"}


def test_each_guest_gets_its_own_category(api_client, api_engine):
    ids = _categories(api_engine, Cantante=True, Actor=True)
    video_id, (ana, luis) = _seed_video(api_engine, guests=[("Ana", 0.9), ("Luis", 0.8)])
    response = _resolve(api_client, video_id, guests=[
        {"candidate_id": ana, "category_id": ids["Cantante"]},
        {"candidate_id": luis, "category_id": ids["Actor"]},
    ])
    assert response.status_code == 200
    assert _guest_categories(api_engine, "Ana") == {"Cantante"} and _guest_categories(api_engine, "Luis") == {"Actor"}


def test_without_a_category_nothing_changes(api_client, api_engine):
    _categories(api_engine, Cantante=True)
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])
    assert _resolve(api_client, video_id, guests=[{"candidate_id": candidate_id}]).status_code == 200
    assert _guest_categories(api_engine, "Ana") == set() and _catalog_names(api_engine) == ["Cantante"]


# --- errores: se valida todo antes de escribir -------------------------------------------------------

def _assert_nothing_written(engine, candidate_id):
    assert _status(engine, candidate_id) == "pending"
    with Session(engine) as s:
        assert s.scalars(select(Guest)).all() == []


def test_an_unknown_category_is_a_422_and_writes_nothing(api_client, api_engine, caplog):
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])
    response = _resolve(api_client, video_id, guests=[{"candidate_id": candidate_id, "category_id": 9999}])
    assert response.status_code == 422 and "9999" in response.json()["detail"]
    _assert_nothing_written(api_engine, candidate_id)
    assert "app.services.staging_review._validated_categories" in caplog.text


def test_an_inactive_category_is_a_422_and_writes_nothing(api_client, api_engine):
    ids = _categories(api_engine, Antigua=False)
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])
    response = _resolve(api_client, video_id, guests=[{"candidate_id": candidate_id, "category_id": ids["Antigua"]}])
    assert response.status_code == 422 and "desactivada" in response.json()["detail"]
    _assert_nothing_written(api_engine, candidate_id)


def test_a_new_category_named_like_an_inactive_one_is_a_422_and_writes_nothing(api_client, api_engine):
    _categories(api_engine, Antigua=False)
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])
    response = _resolve(api_client, video_id, guests=[{"candidate_id": candidate_id, "new_category": "antigua"}])
    assert response.status_code == 422 and "desactivada" in response.json()["detail"]
    _assert_nothing_written(api_engine, candidate_id)


def test_a_bad_category_in_the_second_guest_leaves_the_first_unwritten_too(api_client, api_engine):
    ids = _categories(api_engine, Cantante=True)
    video_id, (ana, luis) = _seed_video(api_engine, guests=[("Ana", 0.9), ("Luis", 0.8)])
    response = _resolve(api_client, video_id, guests=[
        {"candidate_id": ana, "category_id": ids["Cantante"]},
        {"candidate_id": luis, "category_id": 9999},
    ])
    assert response.status_code == 422
    assert _status(api_engine, ana) == "pending" and _status(api_engine, luis) == "pending"


def test_choosing_both_a_catalog_and_a_new_category_is_a_422(api_client, api_engine):
    ids = _categories(api_engine, Cantante=True)
    video_id, (candidate_id,) = _seed_video(api_engine, guests=[("Ana", 0.9)])
    response = _resolve(api_client, video_id, guests=[
        {"candidate_id": candidate_id, "category_id": ids["Cantante"], "new_category": "Otra"},
    ])
    assert response.status_code == 422
    _assert_nothing_written(api_engine, candidate_id)
