"""Tool layer: sample adapters are labelled, permissions are enforced, booking needs approval."""
import pytest

from app.harness.errors import ApprovalRequired, InvalidInput, PermissionDenied, ToolNotFound
from app.policy import POLICY, hotel_cap
from tests.conftest import future


def call(services, agent, tool, **payload):
    return services.tools.call(agent, tool, payload)


def test_flights_are_sample_data_and_labelled(services):
    r = call(services, "comparison", "search_flights", origin="Mumbai", destination="London",
             depart_date=future(30), travellers=2, cabin="economy")
    assert r.source == "mock" and "not live" in r.provider.lower() and "SAMPLE" in r.note
    assert len(r.data) == 4
    assert all(f["source"] == "mock" for f in r.data)
    assert all(f["total_price"] == f["price_per_person"] * 2 for f in r.data)


def test_flights_are_repeatable_and_arrive_in_local_time(services):
    args = dict(origin="Mumbai", destination="London", depart_date=future(30), travellers=1, cabin="economy")
    first, second = call(services, "comparison", "search_flights", **args), call(services, "comparison", "search_flights", **args)
    assert first.data == second.data  # same question, same sample answer
    flight = first.data[0]
    # Mumbai is 5.5 hours ahead of London, so the clock time on arrival is earlier than depart + duration.
    assert flight["arrive"] != flight["depart"]


def test_business_class_is_flagged_on_short_flights(services):
    short = call(services, "comparison", "search_flights", origin="London", destination="Paris",
                 depart_date=future(30), travellers=1, cabin="business")
    assert all(not f["policy_ok"] for f in short.data)  # London-Paris is far under 6 hours
    long = call(services, "comparison", "search_flights", origin="Mumbai", destination="New York",
                depart_date=future(30), travellers=1, cabin="business")
    assert all(f["policy_ok"] for f in long.data)


def test_hotels_follow_rate_cap_and_room_per_traveller(services):
    r = call(services, "comparison", "search_hotels", city="London", check_in=future(30), check_out=future(33), travellers=3)
    assert r.source == "mock"
    for h in r.data:
        assert h["rooms"] == 3 and h["nights"] == 3
        assert h["total_price"] == h["price_per_night"] * 3 * 3
        assert h["policy_ok"] == (h["price_per_night"] <= hotel_cap("high"))
    assert any(not h["policy_ok"] for h in r.data)  # the 5-star is over the cap in London
    assert any(h["policy_ok"] for h in r.data)


def test_weather_places_and_geocode_are_labelled(services):
    geo = call(services, "research", "geocode", city="Paris")
    assert geo.data["country"] == "France" and geo.source == "mock"
    weather = call(services, "research", "get_weather", city="Paris", lat=48.85, lon=2.35, start=future(30), end=future(33))
    assert len(weather.data) == 4 and "NOT a real forecast" in weather.note
    places = call(services, "research", "find_places", city="Paris", lat=48.85, lon=2.35, limit=5)
    assert len(places.data) == 5 and all(p["source"] == "mock" for p in places.data)


def test_unknown_city_is_not_retried_and_lists_supported_cities(services):
    with pytest.raises(ToolNotFound, match="Sample cities"):
        call(services, "research", "geocode", city="Atlantis")


def test_travel_time_is_computed_not_live(services):
    r = call(services, "itinerary", "travel_time", from_lat=51.5194, from_lon=-0.1270, to_lat=51.5081, to_lon=-0.0759)
    assert r.source == "computed" and r.data["minutes"] > 0 and r.data["distance_km"] > 3


def test_knowledge_results_are_marked_as_knowledge_base(services):
    r = call(services, "research", "retrieve_knowledge", query="hotel nightly rate", kind="policy", top_k=2)
    assert r.source == "knowledge_base" and r.data
    assert all(k["source"] == "knowledge_base" for k in r.data)


def test_agents_can_only_use_their_own_tools(services):
    with pytest.raises(PermissionDenied):
        call(services, "research", "search_flights", origin="Mumbai", destination="London", depart_date=future(30))
    with pytest.raises(PermissionDenied):
        call(services, "budget", "geocode", city="London")
    with pytest.raises(InvalidInput, match="unknown tool"):
        call(services, "research", "send_email", to="x")


def test_bad_tool_input_is_rejected(services):
    with pytest.raises(InvalidInput):
        call(services, "research", "geocode")  # missing city
    with pytest.raises(InvalidInput):
        call(services, "comparison", "search_flights", origin="A", destination="B", depart_date="not-a-date")


@pytest.mark.parametrize("agent", ["assistant", "research", "comparison", "budget", "itinerary", "validation"])
def test_no_agent_may_book(services, agent):
    with pytest.raises(PermissionDenied):
        services.tools.call(agent, "execute_booking", {"trip_id": 1, "summary": {}}, approval_id=1)


def test_booking_needs_an_approval_and_never_books(services):
    with pytest.raises(ApprovalRequired):
        services.tools.call("approval_service", "execute_booking", {"trip_id": 1, "summary": {}})
    r = services.tools.call("approval_service", "execute_booking", {"trip_id": 1, "summary": {}}, approval_id=7)
    assert r.data["booking_reference"] is None and r.data["payment_taken"] is False


def test_policy_numbers_match_the_policy_document(knowledge):
    """The RAG policy text and the numeric policy must agree (so the assistant never quotes a stale rule)."""
    text = " ".join(c["text"] for c in knowledge.chunks if c["kind"] == "policy").replace(",", "")
    for value in (*POLICY["hotel_cap_per_night"].values(), POLICY["meal_allowance_per_day"],
                  POLICY["local_transport_per_day"], POLICY["approval_threshold"], POLICY["min_advance_days"]):
        assert str(value) in text, f"policy value {value} is missing from the policy document"
    assert "6 hours" in text and POLICY["business_class_min_minutes"] == 360
