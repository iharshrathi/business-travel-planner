"""The LangGraph orchestrator: agent order, entry points, retries, failure handling, persistence."""
import pytest

from app.harness.context import RunContext
from app.harness.tracing import Tracer
from app.models import AgentRun, ItineraryVersion
from app.workflow import graph as graph_module
from app.workflow import service
from app.workflow.graph import GRAPH, _after_validation, _retry_itinerary, run_workflow
from tests.conftest import trip_payload

FULL_ORDER = ["research", "comparison", "budget", "itinerary", "validation"]


def run(services, settings, state):
    tracer = Tracer(0)
    ctx = RunContext(settings=settings, tools=services.tools, llm=services.llm, tracer=tracer)
    return run_workflow(state, ctx), tracer


def base_state(**extra):
    from app.domain import TripRequirements
    req = TripRequirements(**trip_payload()).model_dump(mode="json")
    return {"requirements": req, "start_from": "research", **extra}


def test_graph_contains_all_six_agents():
    nodes = set(GRAPH.get_graph().nodes)
    assert {"assistant_agent", "research_agent", "comparison_agent", "budget_agent", "itinerary_agent",
            "validation_agent"} <= nodes


def test_new_trip_runs_agents_in_dependency_order(services, settings):
    final, tracer = run(services, settings, base_state())
    assert tracer.agents_ok() == FULL_ORDER
    assert final["validation"]["passed"] and not final.get("failed")
    assert all(final[k] for k in ("research", "options", "budget", "itinerary", "validation"))


def test_every_agent_run_is_traced_with_its_tool_calls(services, settings):
    _, tracer = run(services, settings, base_state())
    by_agent = {s.agent: s for s in tracer.spans}
    assert {c["tool"] for c in by_agent["research"].tool_calls} == {"geocode", "get_weather", "find_places", "retrieve_knowledge"}
    assert {c["tool"] for c in by_agent["comparison"].tool_calls} == {"search_flights", "search_hotels"}
    assert by_agent["budget"].tool_calls == []
    assert all(s.status == "ok" and s.duration_ms >= 0 for s in tracer.spans)
    assert all(c["source"] == "mock" for s in tracer.spans for c in s.tool_calls if c["tool"] in ("search_flights", "search_hotels"))


@pytest.mark.parametrize("start_from, expected", [
    ("compare", ["comparison", "budget", "itinerary", "validation"]),
    ("budget", ["budget", "itinerary", "validation"]),
    ("itinerary", ["itinerary", "validation"]),
])
def test_replanning_entry_points_skip_finished_stages(services, settings, start_from, expected):
    first, _ = run(services, settings, base_state())
    state = {k: first[k] for k in ("requirements", "research", "options", "budget", "itinerary", "validation")}
    state["start_from"] = start_from
    final, tracer = run(services, settings, state)
    assert tracer.agents_ok() == expected and final["validation"]["passed"]


def test_critical_agent_failure_stops_the_workflow(services, settings, monkeypatch):
    def broken(state, ctx):
        raise RuntimeError("research crashed")

    monkeypatch.setattr(graph_module.AGENTS["research_agent"], "run", broken)
    final, tracer = run(services, settings, base_state())
    assert final["failed"] and "research crashed" in final["errors"][0]["error"]
    assert tracer.agents_ok() == [] and [s.agent for s in tracer.spans] == ["research", "research"][:len(tracer.spans)]
    assert "itinerary" not in final  # later agents never ran with bad data


def test_validation_crash_still_returns_a_plan_flagged_as_unvalidated(services, settings, monkeypatch):
    def broken(state, ctx):
        raise RuntimeError("validator crashed")

    monkeypatch.setattr(graph_module.AGENTS["validation_agent"], "run", broken)
    final, tracer = run(services, settings, base_state())
    assert not final.get("failed") and final["itinerary"] and "validation" not in final
    assert tracer.agents_ok() == FULL_ORDER[:-1]


def test_invalid_agent_output_is_caught_before_the_next_agent_uses_it(services, settings, monkeypatch):
    monkeypatch.setattr(graph_module.AGENTS["budget_agent"], "run", lambda s, c: {"selection": "garbage"})
    final, tracer = run(services, settings, base_state())
    assert final["failed"] and "invalid output" in final["errors"][-1]["error"]
    assert tracer.spans[-1].output_valid is False and "itinerary" not in final


def test_retry_loop_lowers_the_activity_budget():
    state = {"validation": {"expenses": {"activities": 300.0}}, "budget": {"activity_cap": 200.0}}
    update = _retry_itinerary(state)
    assert update["attempts"] == 1 and update["cap_reduction"] == pytest.approx(100.01)
    again = _retry_itinerary({**state, **update})  # effective cap is now ~100; still 200 over -> larger cut
    assert again["attempts"] == 2 and again["cap_reduction"] > update["cap_reduction"]


@pytest.mark.parametrize("report, attempts, failed, expected", [
    ({"issues": [{"code": "ACTIVITY_OVER_CAP"}]}, 0, False, "retry_itinerary"),
    ({"issues": [{"code": "ACTIVITY_OVER_CAP"}]}, 2, False, "__end__"),  # retry limit reached
    ({"issues": [{"code": "BUDGET_EXCEEDED"}]}, 0, False, "__end__"),  # not fixable by the itinerary agent
    ({"issues": []}, 0, False, "__end__"),
    (None, 0, False, "__end__"),
    ({"issues": [{"code": "ACTIVITY_OVER_CAP"}]}, 0, True, "__end__"),
])
def test_retry_routing(report, attempts, failed, expected):
    state = {"attempts": attempts, "failed": failed}
    if report is not None:
        state["validation"] = report
    assert _after_validation(state) == expected


def test_retry_actually_fixes_an_overspending_itinerary(services, settings, monkeypatch):
    """First itinerary ignores the cap (a simulated bug); validation catches it; the retry obeys it."""
    from app.agents import itinerary as itin
    real_run, calls = itin.run, []

    def buggy_first_time(state, ctx):
        calls.append(state.get("cap_reduction", 0))
        if len(calls) == 1:
            state = {**state, "budget": {**state["budget"], "activity_cap": 10_000.0}}
        return real_run(state, ctx)

    first, _ = run(services, settings, base_state())  # a normal plan to start from
    state = {k: first[k] for k in ("requirements", "research", "options", "budget", "itinerary", "validation")}
    state["budget"]["activity_cap"] = 80.0  # little room for paid activities
    state["requirements"]["must_visit"] = ["Tower of London", "St Paul's Cathedral", "The Shard"]  # all paid (184 total)
    state["start_from"] = "itinerary"

    monkeypatch.setattr(graph_module.AGENTS["itinerary_agent"], "run", buggy_first_time)
    final, tracer = run(services, settings, state)
    assert len(calls) == 2 and calls[1] > 0  # validation caught the overspend and the itinerary was planned again
    assert final["validation"]["passed"] and final["itinerary"]["activities_cost"] <= 80.0
    assert tracer.agents_ok().count("itinerary") == 2 and tracer.agents_ok().count("validation") == 2


# ---- persistence ---------------------------------------------------------------------
def test_plan_trip_saves_version_logs_and_status(db, services, trip_factory):
    trip = trip_factory()
    result = service.plan_trip(db, services, trip)
    assert result.version == 1 and not result.failed and trip.status == "planned"
    version = db.query(ItineraryVersion).one()
    assert set(version.data) >= {"research", "options", "budget", "itinerary", "validation", "workflow_id", "agents_run"}
    assert db.query(AgentRun).count() == 5
    assert {r.workflow_id for r in db.query(AgentRun)} == {version.data["workflow_id"]}


def test_over_budget_trip_needs_attention_and_has_alternatives(db, services, trip_factory):
    trip = trip_factory(budget_total=1500)
    service.plan_trip(db, services, trip)
    assert trip.status == "needs_attention"
    assert service.latest_version(db, trip.id).data["budget"]["alternatives"]


def test_failed_first_plan_is_logged_and_marks_trip_failed(db, services, trip_factory):
    trip = trip_factory(destinations=["Atlantis"], meetings=[])
    result = service.plan_trip(db, services, trip)
    assert result.failed and trip.status == "failed" and "Atlantis" in result.reply
    assert db.query(ItineraryVersion).count() == 0
    runs = db.query(AgentRun).all()
    assert runs and runs[0].status == "failed" and "Atlantis" in runs[0].error  # the failure is in the execution log
