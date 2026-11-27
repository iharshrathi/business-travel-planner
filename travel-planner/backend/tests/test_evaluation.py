"""Evaluation metrics and the offline benchmark."""
from app.evaluation import evaluate, run_benchmark
from app.workflow import service


def test_metrics_for_a_healthy_trip(db, user, services, planned):
    m = evaluate(db, user.id)
    assert m["agent_runs"] == 5 and m["task_completion_rate"] == 1.0
    assert m["tool_call_success_rate"] == 1.0 and m["tool_calls"] > 10
    assert m["response_validity_rate"] == 1.0 and m["planning_accuracy"] == 1.0 and m["plans_passing_validation"] == 1.0
    assert m["tool_calls_retried"] == 0 and m["tool_calls_using_fallback"] == 0


def test_failures_lower_the_metrics(db, user, services, planned, trip_factory):
    bad = trip_factory(destinations=["Atlantis"], meetings=[])
    service.plan_trip(db, services, bad)
    overall = evaluate(db, user.id)
    assert overall["task_completion_rate"] < 1.0 and overall["tool_call_success_rate"] < 1.0
    only_bad = evaluate(db, user.id, bad.id)
    assert only_bad["task_completion_rate"] == 0.0 and only_bad["plans_checked"] == 0 and only_bad["planning_accuracy"] is None
    assert evaluate(db, user.id, planned.id)["task_completion_rate"] == 1.0  # per-trip view is separate


def test_metrics_count_retries_and_fallbacks(db, user, services, trip_factory):
    from app.harness.errors import ToolError
    from app.harness.tools import ToolSpec
    from app.tools.maps import GeocodeIn, geocode_offline

    def dead(args):
        raise ToolError("down")

    services.tools.register(ToolSpec("geocode", "x", GeocodeIn, geocode_offline, dead, live_enabled=lambda: True))
    trip = trip_factory()
    service.plan_trip(db, services, trip)
    m = evaluate(db, user.id)
    assert m["tool_calls_using_fallback"] >= 2 and m["tool_calls_retried"] >= 2
    assert m["task_completion_rate"] == 1.0  # the system recovered
    plan = service.latest_version(db, trip.id).data
    assert plan["research"]["destinations"][0]["geo_source"] == "mock"  # and the data is labelled as sample


def test_benchmark_passes_all_scenarios():
    result = run_benchmark()
    failed = [r for r in result["results"] if not r["passed"]]
    assert not failed, failed
    assert result["accuracy"] == 1.0 and result["scenarios"] >= 10
    assert result["metrics"]["response_validity_rate"] == 1.0
