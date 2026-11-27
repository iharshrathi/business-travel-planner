"""Validation Agent: independent checks on the finished plan. It never edits the plan, it only reports.

Errors make the plan invalid (the orchestrator may retry the owning agent).
Warnings need a human decision (e.g. over budget). Info is for awareness.
"""
from ..domain import (BudgetPlan, ComparisonOutput, CostBreakdown, ItineraryPlan, KnowledgeSnippet, ResearchOutput,
                      TripRequirements, ValidationCheck, ValidationIssue, ValidationReport, parse_hhmm)
from ..harness.context import AgentContext
from ..planning_utils import trip_days
from ..policy import POLICY, advance_days
from .budget import committed_costs
from .itinerary import PACE_COUNT

MEETING_ARRIVAL_BUFFER = 60  # a meeting must start this long after landing
MEETING_DEPARTURE_BUFFER = 120  # ...and end this long before departure


def run(state: dict, ctx: AgentContext) -> ValidationReport:
    req = TripRequirements(**state["requirements"])
    research = ResearchOutput(**state["research"])
    options = ComparisonOutput(**state["options"])
    budget = BudgetPlan(**state["budget"])
    plan = ItineraryPlan(**state["itinerary"])

    issues: list[ValidationIssue] = []
    checks: list[ValidationCheck] = []

    def check(name: str, found: list[ValidationIssue], detail: str = "") -> None:
        issues.extend(found)
        checks.append(ValidationCheck(name=name, passed=not any(i.severity == "error" for i in found), detail=detail))

    places = {p.id: p for b in research.destinations for p in b.places}
    out = next(f for f in options.outbound if f.id == budget.selection.outbound_id)
    inn = next(f for f in options.inbound if f.id == budget.selection.inbound_id)
    hotels = [next(h for h in options.hotels[c] if h.id == hid) for c, hid in budget.selection.hotels.items()]

    # 1. every trip day is planned
    expected = trip_days(req)
    covered = [d.date for d in plan.days] == expected
    check("all_days_planned", [] if covered else [ValidationIssue(
        code="DAYS_MISMATCH", severity="error", owner="itinerary",
        message=f"Itinerary has {len(plan.days)} day(s) but the trip has {len(expected)}.")])

    # 2. company policy on flights and hotels
    found = [ValidationIssue(code="POLICY_FLIGHT", severity="warning", owner="comparison",
                             message=f"{f.airline} {f.origin} to {f.destination} breaks the cabin policy.")
             for f in (out, inn) if not f.policy_ok]
    found += [ValidationIssue(code="POLICY_HOTEL", severity="warning", owner="comparison",
                              message=f"{h.name} (${h.price_per_night:,.0f}/night) is over the nightly rate cap.")
              for h in hotels if not h.policy_ok]
    check("company_policy", found)

    # 3. no overlapping blocks
    found = []
    for day in plan.days:
        timed = sorted(day.blocks, key=lambda b: (b.start, b.end))
        for a, b in zip(timed, timed[1:]):
            if parse_hhmm(b.start) < parse_hhmm(a.end):
                clash = {a.kind, b.kind}
                if "meeting" in clash and clash & {"flight", "transfer"}:
                    meeting = a if a.kind == "meeting" else b
                    other = b if meeting is a else a
                    found.append(ValidationIssue(
                        code="MEETING_CONFLICT", severity="error", owner="requirements", day=day.day_number,
                        message=f"Meeting '{meeting.title}' on {day.date} overlaps your {other.kind} "
                                f"({other.start}-{other.end}). Move the meeting or the travel."))
                else:
                    found.append(ValidationIssue(
                        code="OVERLAP", severity="error", owner="itinerary", day=day.day_number,
                        message=f"'{a.title}' and '{b.title}' overlap on {day.date}."))
    check("no_overlaps", found)

    # 4. meetings leave time to land / to get to the airport
    found = []
    first, last = plan.days[0], plan.days[-1]
    if out.arrive[:10] == out.depart[:10]:
        landing = parse_hhmm(out.arrive[11:16])
        found += [ValidationIssue(code="MEETING_TOO_EARLY", severity="error", owner="requirements", day=1,
                                  message=f"Meeting '{b.title}' starts before you can reach it (landing {out.arrive[11:16]}).")
                  for b in first.blocks if b.kind == "meeting" and parse_hhmm(b.start) < landing + MEETING_ARRIVAL_BUFFER]
    departure = parse_hhmm(inn.depart[11:16])
    found += [ValidationIssue(code="MEETING_TOO_LATE", severity="error", owner="requirements", day=last.day_number,
                              message=f"Meeting '{b.title}' ends too close to your flight (departs {inn.depart[11:16]}).")
              for b in last.blocks if b.kind == "meeting" and parse_hhmm(b.end) > departure - MEETING_DEPARTURE_BUFFER]
    check("meetings_feasible", found)

    # 5. opening hours and closed days
    found = []
    for day in plan.days:
        for b in day.blocks:
            place = places.get(b.place_id or "")
            if b.kind == "activity" and place:
                if day.date.weekday() in place.closed_days:
                    found.append(ValidationIssue(code="CLOSED_DAY", severity="error", owner="itinerary", day=day.day_number,
                                                 message=f"{place.name} is closed on {day.date:%A}."))
                elif parse_hhmm(b.start) < parse_hhmm(place.open) or parse_hhmm(b.end) > parse_hhmm(place.close):
                    found.append(ValidationIssue(code="OUTSIDE_HOURS", severity="error", owner="itinerary", day=day.day_number,
                                                 message=f"{place.name} is scheduled outside its opening hours."))
    check("opening_hours", found)

    # 6. travel time between consecutive activities, and pace
    found = []
    for day in plan.days:
        acts = sorted((b for b in day.blocks if b.kind == "activity"), key=lambda b: b.start)
        for a, b in zip(acts, acts[1:]):
            if parse_hhmm(b.start) - parse_hhmm(a.end) < b.travel_minutes:
                found.append(ValidationIssue(code="TRAVEL_TIME", severity="error", owner="itinerary", day=day.day_number,
                                             message=f"Not enough time to travel from '{a.title}' to '{b.title}'."))
        if len(acts) > PACE_COUNT[req.preferences.pace]:
            found.append(ValidationIssue(code="PACE", severity="error", owner="itinerary", day=day.day_number,
                                         message=f"Too many activities for a {req.preferences.pace} pace."))
    check("travel_time_and_pace", found)

    # 7. money: recompute the expenses from the plan itself, then compare with the budget
    committed = committed_costs(req, out, inn, hotels, sum(t.total_price for t in options.transfers))
    spent = round(sum(b.cost for d in plan.days for b in d.blocks if b.kind == "activity"), 2)
    expenses = CostBreakdown(**{**committed.model_dump(exclude={"total"}), "activities": spent})
    found = []
    if spent > budget.activity_cap + 0.01:
        found.append(ValidationIssue(
            code="ACTIVITY_OVER_CAP", severity="error", owner="itinerary",
            message=f"Activities cost ${spent:,.2f} but only ${budget.activity_cap:,.2f} is available."))
    check("activity_budget", found)
    parts = expenses.flights + expenses.transfers + expenses.lodging + expenses.meals + expenses.local_transport + expenses.activities
    check("expense_arithmetic", [] if abs(parts - expenses.total) < 0.01 else [ValidationIssue(
        code="ARITHMETIC", severity="error", owner="budget", message="Expense lines do not add up to the total.")])
    within = expenses.total <= req.budget_total + 0.01
    check("total_within_budget", [] if within else [ValidationIssue(
        code="BUDGET_EXCEEDED", severity="warning", owner="budget",
        message=f"Estimated total ${expenses.total:,.2f} is ${expenses.total - req.budget_total:,.2f} over the "
                f"${req.budget_total:,.2f} budget. See the suggested alternatives.")])

    # 8. data honesty: sample data must be flagged
    sources = {out.source, inn.source, *[h.source for h in hotels]}
    check("sources_labelled", [ValidationIssue(
        code="SAMPLE_DATA", severity="warning", owner="data",
        message="Flights and hotels are SAMPLE data from a development adapter, not live availability. "
                "Do not book from these prices.")] if "mock" in sources else [])

    # 9. meetings in a city that is not on the trip
    check("meeting_cities", [ValidationIssue(
        code="MEETING_CITY", severity="warning", owner="requirements",
        message=f"Meeting '{m.title}' is in {m.city}, which is not a trip destination.")
        for m in req.meetings if m.city and m.city not in req.destinations])

    # 10. approvals (informational): uses the policy knowledge base to cite the rule
    signoff = expenses.total > POLICY["approval_threshold"] or advance_days(req.start_date) < POLICY["min_advance_days"]
    found = []
    if signoff:
        hit = ctx.call("retrieve_knowledge", {"query": "manager sign-off approval before booking", "top_k": 1, "kind": "policy"}).data
        rule = f" (policy: {KnowledgeSnippet(**hit[0]).section})" if hit else ""
        found.append(ValidationIssue(code="SIGNOFF_REQUIRED", severity="info", owner="data",
                                     message=f"This trip needs manager sign-off before booking{rule}."))
    check("approval_rules", found)

    return ValidationReport(passed=not any(i.severity == "error" for i in issues), issues=issues, checks=checks,
                            expenses=expenses, within_budget=within, needs_manager_signoff=signoff)
