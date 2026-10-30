"""Pruebas de la asignación de categoría en lote (`POST /guests/bulk/categories`)."""
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.catalogs import GuestCategory
from app.models.guest import Guest


def _seed(engine, guests=3, inactive_category=False) -> dict:
    with Session(engine) as s:
        singer, actor = GuestCategory(name="Cantante"), GuestCategory(name="Actor")
        old = GuestCategory(name="Antigua", is_active=False)
        s.add_all([singer, actor, old])
        people = [Guest(full_name=f"Invitado {i}") for i in range(guests)]
        s.add_all(people)
        s.flush()
        people[0].categories = [actor]            # ya tiene otra categoría: debe conservarla
        people[1].categories = [singer]           # ya es cantante
        old_guest = Guest(full_name="Con categoría antigua", categories=[old])
        s.add(old_guest)
        s.commit()
        return {
            "singer": singer.id, "actor": actor.id, "old": old.id,
            "guests": [p.id for p in people], "old_guest": old_guest.id,
        }


def _categories(engine, guest_id) -> set[str]:
    with Session(engine) as s:
        return {c.name for c in s.get(Guest, guest_id).categories}


def _post(client, ids, **body):
    return client.post("/guests/bulk/categories", json={"guest_ids": ids, **body})


def test_requires_a_session(api_client):
    anonymous = TestClient(api_client.app)
    assert _post(anonymous, [1], category_id=1).status_code == 401


def test_add_assigns_the_category_keeps_the_others_and_counts_unchanged(api_client, api_engine):
    ids = _seed(api_engine)
    response = _post(api_client, ids["guests"], category_id=ids["singer"])

    assert response.status_code == 200
    assert response.json() == {"changed": 2, "unchanged": 1, "not_found": []}  # el segundo ya era cantante
    assert _categories(api_engine, ids["guests"][0]) == {"Actor", "Cantante"}
    assert _categories(api_engine, ids["guests"][1]) == {"Cantante"}
    assert _categories(api_engine, ids["guests"][2]) == {"Cantante"}


def test_add_twice_is_idempotent(api_client, api_engine):
    ids = _seed(api_engine)
    _post(api_client, ids["guests"], category_id=ids["singer"])
    again = _post(api_client, ids["guests"], category_id=ids["singer"]).json()
    assert again == {"changed": 0, "unchanged": 3, "not_found": []}
    assert _categories(api_engine, ids["guests"][0]) == {"Actor", "Cantante"}


def test_remove_only_takes_that_category_away(api_client, api_engine):
    ids = _seed(api_engine)
    response = _post(api_client, ids["guests"], category_id=ids["actor"], action="remove")

    assert response.json() == {"changed": 1, "unchanged": 2, "not_found": []}
    assert _categories(api_engine, ids["guests"][0]) == set()
    assert _categories(api_engine, ids["guests"][1]) == {"Cantante"}


def test_repeated_ids_count_once(api_client, api_engine):
    ids = _seed(api_engine)
    g = ids["guests"][2]
    response = _post(api_client, [g, g, g], category_id=ids["singer"])
    assert response.json() == {"changed": 1, "unchanged": 0, "not_found": []}


def test_missing_guests_are_reported_and_the_rest_is_applied(api_client, api_engine):
    ids = _seed(api_engine)
    response = _post(api_client, [ids["guests"][2], 9999, 8888], category_id=ids["singer"])
    assert response.json() == {"changed": 1, "unchanged": 0, "not_found": [9999, 8888]}
    assert _categories(api_engine, ids["guests"][2]) == {"Cantante"}


def test_unknown_category_is_a_clear_422_and_changes_nothing(api_client, api_engine, caplog):
    ids = _seed(api_engine)
    response = _post(api_client, ids["guests"], category_id=9999)
    assert response.status_code == 422 and "9999" in response.json()["detail"]
    assert _categories(api_engine, ids["guests"][2]) == set()
    assert "app.services.guests.bulk_categories" in caplog.text


def test_an_inactive_category_cannot_be_added_but_can_be_removed(api_client, api_engine):
    ids = _seed(api_engine)
    add = _post(api_client, ids["guests"], category_id=ids["old"])
    assert add.status_code == 422 and "desactivada" in add.json()["detail"]

    remove = _post(api_client, [ids["old_guest"]], category_id=ids["old"], action="remove")
    assert remove.json() == {"changed": 1, "unchanged": 0, "not_found": []}
    assert _categories(api_engine, ids["old_guest"]) == set()


def test_invalid_requests_are_422(api_client, api_engine):
    ids = _seed(api_engine)
    assert _post(api_client, [], category_id=ids["singer"]).status_code == 422
    assert _post(api_client, list(range(1, 202)), category_id=ids["singer"]).status_code == 422
    assert _post(api_client, ids["guests"], category_id=ids["singer"], action="borrar").status_code == 422
    assert api_client.post("/guests/bulk/categories", json={"guest_ids": ids["guests"]}).status_code == 422


def test_the_bulk_route_does_not_clash_with_the_guest_routes(api_client, api_engine):
    ids = _seed(api_engine)
    assert api_client.get(f"/guests/{ids['guests'][0]}").status_code == 200
    assert api_client.get("/guests/bulk").status_code == 422  # "bulk" no es un id de invitado
