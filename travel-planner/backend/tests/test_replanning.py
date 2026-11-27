"""Dynamic replanning: natural-language changes update the existing trip instead of starting over."""
from datetime import timedelta

import pytest

from app.agents.intents import find_dates, parse_message
from app.models import AgentRun, TripChange
from app.workflow import service
from tests.conftest import future


def itinerary_of(db, trip):
    return service.latest_version(db, trip.id).data["itinerary"]


def titles(day):
    return [b["title"] for b in day["blocks"] if b["kind"] == "activity"]


# ---- understanding messages ---------------------------------------------------------
@pytest.mark.parametrize("text, kind, field, value", [
    ("Reduce the budget by 10%", "change_budget", "value", 10.0),
    ("cut the budget by $500", "change_budget", "value", 500.0),
    ("set the budget to 4000", "change_budget", "value", 4000.0),
    ("increase the budget by 15 percent", "change_budget", "value", 15.0),
    ("make it cheaper", "change_budget", "value", 10.0),
    ("Add Paris", "add_destination", "city", "Paris"),
    ("add another destination, Berlin", "add_destination", "city", "Berlin"),
    ("also visit New York for two days", "add_destination", "city", "New York"),
    ("Replace the Tower of London with Borough Market", "replace_place", "new_place", "Borough Market"),
    ("remove the Shard from the itinerary", "replace_place", "old_place", "Shard"),
    ("make it 4 travellers", "change_travellers", "travellers", 4),
    ("add 2 more people", "change_travellers", "travellers_delta", 2),
    ("we are now 3 colleagues", "change_travellers", "travellers", 3),
    ("book it", "request_booking", None, None),
    ("What is the hotel limit?", "ask_question", None, None),
    ("blah blah", "unknown", None, None),
])
def test_rule_based_understanding(text, kind, field, value):
    intent = parse_message(text)[0]
    assert intent.type == kind
    if field:
        assert getattr(intent, field) == value


def test_budget_direction_is_understood():
    assert parse_message("reduce the budget by 10%")[0].budget_mode == "reduce_percent"
    assert parse_message("increase the budget by 10%")[0].budget_mode == "increase_percent"
    assert parse_message("reduce the budget by 500")[0].budget_mode == "reduce_amount"
    assert parse_message("set the budget to 4000")[0].budget_mode == "set"


def test_date_formats_and_shifts():
    assert [d.isoformat() for d in find_dates("from 2026-12-10 to 10 Dec 2026 or Dec 12, 2026")] == ["2026-12-10", "2026-12-10", "2026-12-12"]
    i = parse_message("change the dates to 2030-03-10 - 2030-03-14")[0]
    assert (i.type, i.start_date.isoformat(), i.end_date.isoformat()) == ("change_dates", "2030-03-10", "2030-03-14")
    assert parse_message("push the trip back by 1 week")[0].shift_days == 7
    assert parse_message("move the trip 3 days earlier")[0].shift_days == -3


def test_one_message_can_contain_several_requests():
    kinds = [i.type for i in parse_message("reduce the budget by 10% and add Paris")]
    assert kinds == ["change_budget", "add_destination"]


# ---- the five replanning examples from the brief ------------------------------------
def test_reduce_total_budget_reuses_flights_and_hotels(db, services, planned):
    before = service.latest_version(db, planned.id).data
    result = service.chat(db, services, planned, "Reduce the total budget by 10%")
    after = service.latest_version(db, planned.id).data
    assert result.agents_rerun == ["budget", "itinerary", "validation"]  # no new flight/hotel searches
    assert planned.requirements["budget_total"] == 8100 and after["budget"]["budget_total"] == 8100
    assert after["options"] == before["options"] and after["research"] == before["research"]
    assert result.version == 2


def test_budget_cut_below_cost_shows_alternatives(db, services, planned):
    result = service.chat(db, services, planned, "set the budget to 1500")
    plan = service.latest_version(db, planned.id).data
    assert plan["budget"]["status"] == "over_budget" and plan["budget"]["alternatives"]
    assert planned.status == "needs_attention" and "over budget" in result.reply


def test_add_another_destination_keeps_existing_context(db, services, planned):
    result = service.chat(db, services, planned, "Add another destination: Paris")
    req = planned.requirements
    assert req["destinations"] == ["London", "Paris"] and req["travellers"] == 2 and req["budget_total"] == 9000
    assert req["meetings"] and req["cost_centre"] == "CC-1042"  # nothing else was lost
    plan = service.latest_version(db, planned.id).data
    assert {d["city"] for d in plan["itinerary"]["days"]} == {"London", "Paris"}
    assert set(plan["budget"]["selection"]["hotels"]) == {"London", "Paris"}
    assert result.agents_rerun[0] == "research" and len(result.agents_rerun) == 5


def test_adding_a_city_extends_a_too_short_trip(db, services, trip_factory):
    trip = trip_factory(end_date=future(31).isoformat(), meetings=[])  # only 1 night
    service.plan_trip(db, services, trip)
    result = service.chat(db, services, trip, "add Paris")
    assert trip.requirements["end_date"] == future(32).isoformat()
    assert "extended the trip by one night" in result.reply


def test_replace_attraction_only_changes_that_day(db, services, trip_factory):
    trip = trip_factory(meetings=[])
    service.plan_trip(db, services, trip)
    before = itinerary_of(db, trip)
    day_index, removed = next((i, titles(d)[0]) for i, d in enumerate(before["days"]) if titles(d))
    result = service.chat(db, services, trip, f"Replace {removed} with Science Museum")
    after = itinerary_of(db, trip)
    assert result.agents_rerun == ["itinerary", "validation"]  # nothing else is searched or re-priced
    assert removed not in titles(after["days"][day_index]) and "Science Museum" in sum((titles(d) for d in after["days"]), [])
    for i, (old, new) in enumerate(zip(before["days"], after["days"])):
        if i != day_index and not (set(titles(old)) ^ set(titles(new))) <= {"Science Museum"}:
            pytest.fail(f"day {i} changed unexpectedly: {titles(old)} -> {titles(new)}")
    unchanged = [i for i, (o, n) in enumerate(zip(before["days"], after["days"])) if o == n]
    assert len(unchanged) >= len(before["days"]) - 2


def test_replacing_with_a_place_that_does_not_exist_is_reported_honestly(db, services, planned):
    result = service.chat(db, services, planned, "replace the Tower of London with Hogwarts")
    assert "could not find 'Hogwarts'" in result.reply
    assert "Hogwarts" not in str(itinerary_of(db, planned)["days"])


def test_removed_attraction_stays_removed_in_later_replans(db, services, trip_factory):
    trip = trip_factory(meetings=[])
    service.plan_trip(db, services, trip)
    removed = next(t for d in itinerary_of(db, trip)["days"] for t in titles(d))
    service.chat(db, services, trip, f"remove {removed}")
    service.chat(db, services, trip, "reduce the budget by 5%")  # a different change later on
    assert removed not in str(itinerary_of(db, trip)["days"])  # the wish was remembered


def test_change_travel_dates_moves_meetings_and_reprices(db, services, planned):
    new_start = future(45)
    service.chat(db, services, planned, f"Change the travel dates to {new_start} - {new_start + timedelta(days=3)}")
    req = planned.requirements
    assert req["start_date"] == new_start.isoformat() and req["meetings"][0]["day"] == (new_start + timedelta(days=1)).isoformat()
    plan = service.latest_version(db, planned.id).data
    assert plan["itinerary"]["days"][0]["date"] == new_start.isoformat()
    assert plan["options"]["outbound"][0]["depart"].startswith(new_start.isoformat())
    assert plan["validation"]["passed"]


def test_shifting_dates_by_a_week(db, services, planned):
    start = future(30)
    service.chat(db, services, planned, "push the trip back by 1 week")
    assert planned.requirements["start_date"] == (start + timedelta(days=7)).isoformat()


def test_invalid_date_change_is_refused_and_plan_untouched(db, services, planned):
    version = planned.current_version
    result = service.chat(db, services, planned, f"change the dates to {future(-10)} - {future(-7)}")
    assert "in the past" in result.reply and not result.replanned and planned.current_version == version


def test_change_number_of_travellers_reprices_rooms_and_flights(db, services, planned):
    before = service.latest_version(db, planned.id).data
    result = service.chat(db, services, planned, "Make it 3 travellers")
    after = service.latest_version(db, planned.id).data
    assert result.agents_rerun == ["comparison", "budget", "itinerary", "validation"]
    assert planned.requirements["travellers"] == 3
    hotel = next(h for h in after["options"]["hotels"]["London"] if h["id"] == after["budget"]["selection"]["hotels"]["London"])
    assert hotel["rooms"] == 3
    assert after["budget"]["committed"]["total"] > before["budget"]["committed"]["total"]


def test_adding_people_is_relative_and_bounds_are_enforced(db, services, planned):
    service.chat(db, services, planned, "add 2 more people")
    assert planned.requirements["travellers"] == 4
    result = service.chat(db, services, planned, "make it 99 travellers")
    assert planned.requirements["travellers"] == 4 and "between 1 and 20" in result.reply


def test_unknown_city_leaves_the_plan_unchanged(db, services, planned):
    before_req, version = dict(planned.requirements), planned.current_version
    result = service.chat(db, services, planned, "add Atlantis")
    assert result.failed and planned.requirements == before_req and planned.current_version == version
    assert "Your plan is unchanged" in result.reply and "Atlantis" in result.reply


def test_every_change_is_recorded_with_the_agents_that_reran(db, services, planned):
    service.chat(db, services, planned, "reduce the budget by 10%")
    service.chat(db, services, planned, "make it 3 travellers")
    changes = db.query(TripChange).order_by(TripChange.id).all()
    assert [c.version for c in changes] == [2, 3]
    assert changes[0].request_text == "reduce the budget by 10%" and "budget changed" in changes[0].changes[0]
    assert changes[1].agents_rerun == ["comparison", "budget", "itinerary", "validation"]
    assert all(c.approved_by_user for c in changes)


def test_replans_are_logged_per_agent(db, services, planned):
    service.chat(db, services, planned, "reduce the budget by 10%")
    assert db.query(AgentRun).filter(AgentRun.agent == "assistant").count() == 1
    assert db.query(AgentRun).filter(AgentRun.agent == "budget").count() == 2  # initial plan + replan
    assert db.query(AgentRun).filter(AgentRun.agent == "research").count() == 1  # not repeated


def test_two_requests_in_one_message(db, services, planned):
    result = service.chat(db, services, planned, "reduce the budget by 10% and make it 3 travellers")
    assert planned.requirements["budget_total"] == 8100 and planned.requirements["travellers"] == 3
    assert result.agents_rerun[0] == "comparison"  # restarts at the earliest affected stage
    assert result.version == 2  # one combined replan, not two


def test_unclear_message_gets_help_not_a_replan(db, services, planned):
    result = service.chat(db, services, planned, "make it more fun")
    assert not result.replanned and "I can change" in result.reply and planned.current_version == 1


def test_form_edit_uses_the_same_minimal_replanning(db, services, planned):
    new = {**planned.requirements, "budget_total": 7000.0}
    assert service.stage_for_changes(planned.requirements, new) == "budget"
    assert service.stage_for_changes(planned.requirements, {**new, "budget_total": 9000, "title": "renamed"}) is None
    assert service.stage_for_changes(planned.requirements, {**new, "travellers": 5}) == "compare"
    assert service.stage_for_changes(planned.requirements, {**new, "destinations": ["Paris"]}) == "research"
    prefs = {**planned.requirements["preferences"], "pace": "packed"}
    assert service.stage_for_changes(planned.requirements, {**planned.requirements, "preferences": prefs}) == "itinerary"
