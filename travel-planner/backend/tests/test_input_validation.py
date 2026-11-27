"""Invalid and incomplete user input must be rejected clearly, never crash the system."""
import pytest
from pydantic import ValidationError

from app.domain import Meeting, TripRequirements
from tests.conftest import future, trip_payload


@pytest.mark.parametrize("change, expected", [
    ({"end_date": future(30).isoformat()}, "end_date must be after"),
    ({"end_date": future(20).isoformat()}, "end_date must be after"),
    ({"travellers": 0}, "greater than or equal to 1"),
    ({"travellers": 21}, "less than or equal to 20"),
    ({"budget_total": 0}, "greater than 0"),
    ({"budget_total": -50}, "greater than 0"),
    ({"destinations": []}, "at least 1"),
    ({"destinations": ["London", "london"]}, "different cities"),
    ({"destinations": ["Mumbai"]}, "origin and destination must be different"),
    ({"destinations": ["London", "Paris", "Berlin", "New York", "Singapore"]}, "at most 4"),
    ({"end_date": future(100).isoformat()}, "longer than 30 nights"),
    ({"origin": ""}, "at least 2"),
    ({"title": ""}, "at least 1"),
])
def test_bad_requirements_are_rejected(change, expected):
    with pytest.raises(ValidationError) as err:
        TripRequirements(**trip_payload(**change))
    assert expected in str(err.value)


def test_missing_required_fields_are_reported():
    with pytest.raises(ValidationError) as err:
        TripRequirements(title="x")
    missing = {e["loc"][0] for e in err.value.errors()}
    assert {"origin", "destinations", "start_date", "end_date", "budget_total"} <= missing


def test_each_destination_needs_a_night():
    with pytest.raises(ValidationError, match="at least one night per destination"):
        TripRequirements(**trip_payload(destinations=["London", "Paris"], end_date=future(31).isoformat()))


def test_meeting_must_be_inside_trip_dates_and_have_valid_times():
    with pytest.raises(ValidationError, match="outside the trip dates"):
        TripRequirements(**trip_payload(meetings=[{"title": "M", "day": future(5).isoformat(), "start": "10:00", "end": "11:00"}]))
    with pytest.raises(ValidationError):
        Meeting(title="M", day=future(31), start="25:00", end="26:00")
    with pytest.raises(ValidationError, match="end after it starts"):
        Meeting(title="M", day=future(31), start="14:00", end="13:00")


def test_city_names_are_cleaned_up():
    req = TripRequirements(**trip_payload(origin="  bombay ", destinations=["new york city"]))
    assert req.origin == "Mumbai" and req.destinations == ["New York"]


def test_past_start_date_is_flagged():
    req = TripRequirements(**trip_payload(start_date=future(-5).isoformat(), end_date=future(-2).isoformat(), meetings=[]))
    with pytest.raises(ValueError, match="in the past"):
        req.ensure_future_dates()


# ---- the same problems through the HTTP API
def test_api_returns_422_for_bad_trip(client, auth):
    r = client.post("/api/trips", json=trip_payload(travellers=0), headers=auth)
    assert r.status_code == 422
    r = client.post("/api/trips", json={"title": "incomplete"}, headers=auth)
    assert r.status_code == 422
    r = client.post("/api/trips", json=trip_payload(start_date=future(-5).isoformat(), end_date=future(-2).isoformat(), meetings=[]), headers=auth)
    assert r.status_code == 422 and "past" in r.json()["detail"]


def test_api_rejects_bad_registration_and_login(client):
    assert client.post("/api/auth/register", json={"email": "nope", "name": "A", "password": "password123"}).status_code == 422
    assert client.post("/api/auth/register", json={"email": "a@b.co", "name": "A", "password": "short"}).status_code == 422
    ok = {"email": "dup@example.com", "name": "A", "password": "password123"}
    assert client.post("/api/auth/register", json=ok).status_code == 201
    assert client.post("/api/auth/register", json=ok).status_code == 409
    assert client.post("/api/auth/login", json={"email": "dup@example.com", "password": "wrong-password"}).status_code == 401


def test_api_requires_login(client):
    assert client.get("/api/trips").status_code == 401
    assert client.get("/api/trips", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


def test_empty_chat_message_is_rejected(client, auth):
    trip_id = client.post("/api/trips", json=trip_payload(), headers=auth).json()["id"]
    assert client.post(f"/api/trips/{trip_id}/chat", json={"message": "   "}, headers=auth).status_code == 422
    assert client.post(f"/api/trips/{trip_id}/chat", json={}, headers=auth).status_code == 422


def test_unknown_city_gives_clear_failure_not_a_crash(client, auth):
    r = client.post("/api/trips", json=trip_payload(destinations=["Atlantis"], meetings=[]), headers=auth)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "failed" and "Atlantis" in body["message"]
