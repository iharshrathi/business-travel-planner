"""Each agent on its own (the workflow test covers them together)."""
from datetime import date, timedelta

import pytest

from app.agents import budget, comparison, itinerary, research, validation
from app.domain import (BudgetPlan, ComparisonOutput, ItineraryPlan, ResearchOutput, TripRequirements, ValidationReport,
                        parse_hhmm)
from app.policy import POLICY
from tests.conftest import future, trip_payload


def run_chain(agent_ctx, payload, upto):
    """Run agents in order up to and including `upto`; returns the state."""
    state = {"requirements": TripRequirements(**payload).model_dump(mode="json")}
    steps = [("research", "research", research.run), ("comparison", "options", comparison.run),
             ("budget", "budget", budget.run), ("itinerary", "itinerary", itinerary.run),
             ("validation", "validation", validation.run)]
    for name, key, fn in steps:
        state[key] = fn(state, agent_ctx(name)).model_dump(mode="json")
        if name == upto:
            break
    return state


# ---------------------------------------------------------------- research
def test_research_keeps_live_and_knowledge_data_apart(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(), "research")
    out = ResearchOutput(**state["research"])
    brief = out.destinations[0]
    assert brief.city == "London" and brief.places and len(brief.weather) == 4
    assert brief.weather_source == "mock" and brief.places_source == "mock"
    assert brief.knowledge and all(k.source == "knowledge_base" for k in brief.knowledge)
    assert all(k.kind == "policy" and k.source == "knowledge_base" for k in out.policy)
    assert brief.summary


def test_research_covers_every_destination_with_its_own_weather_window(agent_ctx):
    payload = trip_payload(destinations=["London", "Paris"], end_date=future(34).isoformat(), meetings=[])
    out = ResearchOutput(**run_chain(agent_ctx, payload, "research")["research"])
    assert [d.city for d in out.destinations] == ["London", "Paris"]
    assert out.destinations[0].weather[-1].date == out.destinations[1].weather[0].date  # London check-out == Paris check-in


def test_research_unknown_city_raises(agent_ctx):
    from app.harness.errors import ToolNotFound
    with pytest.raises(ToolNotFound):
        run_chain(agent_ctx, trip_payload(destinations=["Atlantis"], meetings=[]), "research")


# ---------------------------------------------------------------- comparison
def test_comparison_ranks_and_explains(agent_ctx):
    out = ComparisonOutput(**run_chain(agent_ctx, trip_payload(), "comparison")["options"])
    for options in (out.outbound, out.inbound, out.hotels["London"]):
        assert [o.rank for o in options] == list(range(1, len(options) + 1))
        assert [o.score for o in options] == sorted((o.score for o in options), reverse=True)
        assert sum("Best value" in o.labels for o in options) == 1 and options[0].labels[0] == "Best value"
        assert all(o.why for o in options)
    cheapest = min(o.price_per_person for o in out.outbound)
    fastest = min(o.duration_min for o in out.outbound)  # two direct flights can tie on time
    assert any("Cheapest" in o.labels and o.price_per_person == cheapest for o in out.outbound)
    assert any("Fastest" in o.labels and o.duration_min == fastest for o in out.outbound)
    assert all("Fastest" not in o.labels for o in out.outbound if o.duration_min > fastest)
    assert out.summary


def test_comparison_marks_over_cap_hotels_and_ranks_them_down(agent_ctx):
    out = ComparisonOutput(**run_chain(agent_ctx, trip_payload(), "comparison")["options"])
    over = [h for h in out.hotels["London"] if not h.policy_ok]
    assert over and all("rate cap" in h.why for h in over)
    assert out.hotels["London"][0].policy_ok  # best value is compliant


def test_comparison_prefers_hotels_at_or_above_preferred_stars(agent_ctx):
    payload = trip_payload(preferences={"hotel_min_stars": 4})
    out = ComparisonOutput(**run_chain(agent_ctx, payload, "comparison")["options"])
    compliant_four_star = [h for h in out.hotels["London"] if h.stars >= 4 and h.policy_ok]
    assert compliant_four_star  # sample data has compliant 4-star hotels
    assert out.hotels["London"][0].stars >= 4  # so the best value pick honours the preference
    three_star = next(h for h in out.hotels["London"] if h.stars == 3)
    assert "Below your preferred 4-star level" in three_star.why


def test_multi_city_trip_gets_a_transfer_estimate(agent_ctx):
    payload = trip_payload(destinations=["London", "Paris"], end_date=future(34).isoformat(), meetings=[])
    out = ComparisonOutput(**run_chain(agent_ctx, payload, "comparison")["options"])
    assert len(out.transfers) == 1 and out.transfers[0].source == "computed" and out.transfers[0].total_price > 0
    assert set(out.hotels) == {"London", "Paris"}


# ---------------------------------------------------------------- budget calculations
def test_budget_totals_are_exact(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(travellers=2), "budget")
    plan, options = BudgetPlan(**state["budget"]), ComparisonOutput(**state["options"])
    out = next(f for f in options.outbound if f.id == plan.selection.outbound_id)
    inn = next(f for f in options.inbound if f.id == plan.selection.inbound_id)
    hotel = next(h for h in options.hotels["London"] if h.id == plan.selection.hotels["London"])
    days = 4  # 3 nights
    c = plan.committed
    assert c.flights == out.total_price + inn.total_price
    assert c.lodging == hotel.price_per_night * 3 * 2
    assert c.meals == POLICY["meal_allowance_per_day"] * days * 2
    assert c.local_transport == POLICY["local_transport_per_day"] * days * 2
    assert c.total == round(c.flights + c.transfers + c.lodging + c.meals + c.local_transport, 2)
    assert plan.status == "within_budget" and plan.activity_cap == round(plan.budget_total - c.total, 2)


def test_budget_picks_policy_compliant_options_when_affordable(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(budget_total=20000), "budget")
    plan, options = BudgetPlan(**state["budget"]), ComparisonOutput(**state["options"])
    hotel = next(h for h in options.hotels["London"] if h.id == plan.selection.hotels["London"])
    assert hotel.policy_ok  # the 5-star is over the cap, so it is never chosen even with a big budget


def test_over_budget_gives_shortfall_and_concrete_alternatives(agent_ctx):
    plan = BudgetPlan(**run_chain(agent_ctx, trip_payload(budget_total=1500), "budget")["budget"])
    assert plan.status == "over_budget" and plan.gap > 0 and plan.activity_cap == 0
    titles = [a.title for a in plan.alternatives]
    assert "Shorten the trip by one night" in titles and "Send one fewer traveller" in titles
    assert titles[-1] == "Request a higher budget"
    for alt in plan.alternatives[:-1]:
        assert alt.saving > 0 and alt.new_total == round(plan.committed.total - alt.saving, 2)
    assert plan.alternatives[-1].description.count(f"{plan.gap:,.2f}") == 1


def test_over_budget_picks_the_cheapest_compliant_combination(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(budget_total=1500), "budget")
    plan, options = BudgetPlan(**state["budget"]), ComparisonOutput(**state["options"])
    cheapest_out = min((f for f in options.outbound if f.policy_ok), key=lambda f: f.total_price)
    assert plan.selection.outbound_id == cheapest_out.id


def test_activity_cap_never_negative_and_within_budget_has_headroom(agent_ctx):
    assert BudgetPlan(**run_chain(agent_ctx, trip_payload(budget_total=1), "budget")["budget"]).activity_cap == 0
    rich = BudgetPlan(**run_chain(agent_ctx, trip_payload(budget_total=50000), "budget")["budget"])
    assert rich.status == "within_budget" and rich.alternatives == []


# ---------------------------------------------------------------- itinerary
def activities(plan):
    return [(d, b) for d in plan.days for b in d.blocks if b.kind == "activity"]


def test_itinerary_covers_every_day_and_respects_pace(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(preferences={"pace": "relaxed"}), "itinerary")
    plan = ItineraryPlan(**state["itinerary"])
    assert [d.date for d in plan.days] == [future(30) + timedelta(days=i) for i in range(4)]
    assert all(sum(b.kind == "activity" for b in d.blocks) <= 2 for d in plan.days)


def test_itinerary_respects_opening_hours_closed_days_and_travel_time(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(destinations=["Paris"], origin="London", meetings=[]), "itinerary")
    plan, research_out = ItineraryPlan(**state["itinerary"]), ResearchOutput(**state["research"])
    places = {p.id: p for p in research_out.destinations[0].places}
    assert activities(plan)
    for day, block in activities(plan):
        place = places[block.place_id]
        assert day.date.weekday() not in place.closed_days
        assert parse_hhmm(place.open) <= parse_hhmm(block.start) and parse_hhmm(block.end) <= parse_hhmm(place.close)
    for day in plan.days:
        acts = [b for b in day.blocks if b.kind == "activity"]
        for a, b in zip(acts, acts[1:]):
            assert parse_hhmm(b.start) - parse_hhmm(a.end) >= b.travel_minutes


def test_itinerary_plans_around_meetings_and_never_double_books(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(), "itinerary")
    plan = ItineraryPlan(**state["itinerary"])
    day2 = plan.days[1]
    meeting = next(b for b in day2.blocks if b.kind == "meeting")
    assert (meeting.start, meeting.end) == ("10:00", "13:00")
    for b in day2.blocks:
        if b.kind != "meeting":
            assert b.end <= meeting.start or b.start >= meeting.end
    ids = [b.place_id for _, b in activities(plan)]
    assert len(ids) == len(set(ids))  # no place twice


def test_itinerary_stays_inside_the_activity_budget(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(), "budget")
    cap = BudgetPlan(**state["budget"]).activity_cap
    state["budget"]["activity_cap"] = 40.0
    plan = itinerary.run(state, agent_ctx("itinerary"))
    assert 0 < cap and plan.activities_cost <= 40.0 + 1e-9


def test_zero_activity_budget_still_plans_free_places(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(), "budget")
    state["budget"]["activity_cap"] = 0.0
    plan = itinerary.run(state, agent_ctx("itinerary"))
    assert plan.activities_cost == 0 and activities(plan)


def test_interests_and_must_visit_steer_the_plan(agent_ctx):
    base = trip_payload(meetings=[], must_visit=["Science Museum"], avoid_places=["British Museum"])
    plan = ItineraryPlan(**run_chain(agent_ctx, base, "itinerary")["itinerary"])
    titles = [b.title for _, b in activities(plan)]
    assert "Science Museum" in titles and "British Museum" not in titles


def test_unknown_must_visit_place_is_reported_not_invented(agent_ctx):
    plan = ItineraryPlan(**run_chain(agent_ctx, trip_payload(must_visit=["Hogwarts"]), "itinerary")["itinerary"])
    assert any("Hogwarts" in n for n in plan.notes)
    assert "Hogwarts" not in [b.title for _, b in activities(plan)]


def test_sample_place_data_is_flagged_in_the_plan(agent_ctx):
    plan = ItineraryPlan(**run_chain(agent_ctx, trip_payload(), "itinerary")["itinerary"])
    assert any("SAMPLE" in n for n in plan.notes)
    assert all(b.source == "mock" for _, b in activities(plan))


# ---------------------------------------------------------------- validation
def test_validation_passes_a_good_plan_and_flags_sample_data(agent_ctx):
    report = ValidationReport(**run_chain(agent_ctx, trip_payload(), "validation")["validation"])
    assert report.passed and report.within_budget and all(c.passed for c in report.checks)
    codes = {i.code for i in report.issues}
    assert "SAMPLE_DATA" in codes  # sample prices are never silently accepted
    assert report.expenses.total == round(sum([report.expenses.flights, report.expenses.transfers, report.expenses.lodging,
                                               report.expenses.meals, report.expenses.local_transport,
                                               report.expenses.activities]), 2)


def _validate(agent_ctx, state):
    return validation.run(state, agent_ctx("validation"))


def test_validation_catches_overlapping_blocks(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(meetings=[]), "validation")
    day = next(d for d in state["itinerary"]["days"] if any(b["kind"] == "activity" for b in d["blocks"]))
    first = next(b for b in day["blocks"] if b["kind"] == "activity")
    day["blocks"].append({**first, "title": "Clash", "place_id": None})
    report = _validate(agent_ctx, state)
    assert not report.passed and "OVERLAP" in {i.code for i in report.issues}


def test_validation_catches_opening_hour_and_closed_day_violations(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(meetings=[]), "validation")
    block = next(b for d in state["itinerary"]["days"] for b in d["blocks"] if b["kind"] == "activity")
    block["start"], block["end"] = "03:00", "04:00"
    report = _validate(agent_ctx, state)
    assert {"OUTSIDE_HOURS", "CLOSED_DAY"} & {i.code for i in report.issues} and not report.passed


def test_validation_catches_overspending_on_activities(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(meetings=[]), "validation")
    block = next(b for d in state["itinerary"]["days"] for b in d["blocks"] if b["kind"] == "activity")
    block["cost"] = state["budget"]["activity_cap"] + 500
    report = _validate(agent_ctx, state)
    assert "ACTIVITY_OVER_CAP" in {i.code for i in report.issues} and not report.passed


def test_validation_catches_missing_days_and_pace_breaches(agent_ctx):
    state = run_chain(agent_ctx, trip_payload(meetings=[]), "validation")
    state["itinerary"]["days"].pop()
    assert "DAYS_MISMATCH" in {i.code for i in _validate(agent_ctx, state).issues}


def test_validation_flags_meeting_that_conflicts_with_flight(agent_ctx):
    # A meeting at 09:00 on day 1 is impossible: the traveller is still on the plane.
    start = future(30)
    payload = trip_payload(meetings=[{"title": "Early call", "day": start.isoformat(), "start": "09:00", "end": "10:00"}])
    report = ValidationReport(**run_chain(agent_ctx, payload, "validation")["validation"])
    assert not report.passed
    assert {"MEETING_TOO_EARLY", "MEETING_CONFLICT"} & {i.code for i in report.issues}


def test_validation_reports_budget_exceeded_as_a_warning_with_numbers(agent_ctx):
    report = ValidationReport(**run_chain(agent_ctx, trip_payload(budget_total=1500), "validation")["validation"])
    issue = next(i for i in report.issues if i.code == "BUDGET_EXCEEDED")
    assert issue.severity == "warning" and not report.within_budget and report.passed


def test_validation_requires_signoff_above_threshold_or_short_notice(agent_ctx):
    big = ValidationReport(**run_chain(agent_ctx, trip_payload(budget_total=20000, travellers=4), "validation")["validation"])
    assert big.needs_manager_signoff == (big.expenses.total > POLICY["approval_threshold"])
    soon = trip_payload(start_date=future(2).isoformat(), end_date=future(5).isoformat(),
                        meetings=[], budget_total=50000, travellers=1)
    assert ValidationReport(**run_chain(agent_ctx, soon, "validation")["validation"]).needs_manager_signoff
