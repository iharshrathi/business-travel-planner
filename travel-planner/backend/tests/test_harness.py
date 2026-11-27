"""Agent harness: retries, timeouts, fallbacks, output validation, error recovery, tracing."""
import time

import pytest
from pydantic import BaseModel

from app.domain import GeoPoint
from app.harness.errors import ToolError, ToolNotFound
from app.harness.retry import run_with_retry
from app.harness.runner import AgentSpec, run_agent
from app.harness.tools import ToolResult, ToolSpec
from app.harness.context import RunContext
from app.harness.tracing import Tracer
from app.models import AgentRun
from app.tools.maps import GeocodeIn, geocode_offline


# ---- retry and timeout --------------------------------------------------------------
def test_retry_succeeds_after_transient_failures():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise ToolError("temporary outage")
        return "ok"

    result, attempts = run_with_retry(flaky, retries=2, timeout_s=1, backoff_s=0.001)
    assert result == "ok" and attempts == 3


def test_retry_gives_up_after_limit():
    calls = []

    def always_down():
        calls.append(1)
        raise ToolError("down")

    with pytest.raises(ToolError, match="down"):
        run_with_retry(always_down, retries=2, timeout_s=1, backoff_s=0.001)
    assert len(calls) == 3  # first try + 2 retries


def test_non_retryable_errors_are_not_retried():
    calls = []

    def missing():
        calls.append(1)
        raise ToolNotFound("no such city")

    with pytest.raises(ToolNotFound):
        run_with_retry(missing, retries=5, timeout_s=1, backoff_s=0.001)
    assert len(calls) == 1


def test_slow_calls_time_out_and_are_retried():
    calls = []

    def slow():
        calls.append(1)
        time.sleep(0.3)
        return "late"

    with pytest.raises(ToolError, match="timed out"):
        run_with_retry(slow, retries=1, timeout_s=0.05, backoff_s=0.001)
    assert len(calls) == 2


# ---- registry: live -> sample fallback must be labelled -----------------------------
def _registry_with_live(services, live_fn):
    spec = ToolSpec("geocode", "x", GeocodeIn, geocode_offline, live_fn, live_enabled=lambda: True)
    services.tools.register(spec)
    return services.tools


def test_flaky_live_provider_recovers_and_is_traced(services):
    attempts = []

    def live(args):
        attempts.append(1)
        if len(attempts) < 2:
            raise ToolError("503")
        return ToolResult(data={"city": "London", "country": "UK", "lat": 1, "lon": 2, "source": "live", "provider": "X"},
                          source="live", provider="X")

    registry = _registry_with_live(services, live)
    tracer = Tracer(1)
    span = tracer.start("research")
    result = registry.call("research", "geocode", {"city": "London"}, span=span)
    assert result.source == "live"
    call = span.tool_calls[0]
    assert call["ok"] and call["attempts"] == 2 and not call["fallback_used"]


def test_dead_live_provider_falls_back_to_labelled_sample_data(services):
    def live(args):
        raise ToolError("provider down")

    registry = _registry_with_live(services, live)
    span = Tracer(1).start("research")
    result = registry.call("research", "geocode", {"city": "London"}, span=span)
    assert result.source == "mock"  # never presented as live
    assert "Live provider unavailable" in result.note and "sample data" in result.note.lower()
    call = span.tool_calls[0]
    assert call["fallback_used"] and call["attempts"] == services.tools.retries + 1


def test_failed_tool_call_is_recorded_in_trace(services):
    span = Tracer(1).start("research")
    with pytest.raises(ToolNotFound):
        services.tools.call("research", "geocode", {"city": "Atlantis"}, span=span)
    assert span.tool_calls[0]["ok"] is False and "ToolNotFound" in span.tool_calls[0]["error"]


# ---- agent runner ------------------------------------------------------------------
class Out(BaseModel):
    value: int


def _run(services, settings, spec, state=None, retries=1):
    tracer = Tracer(1)
    run = RunContext(settings=settings, tools=services.tools, llm=services.llm, tracer=tracer)
    return run_agent(spec, state or {"requirements": {"x": 1}}, run, retries), tracer


def test_runner_stores_validated_output(services, settings):
    spec = AgentSpec("research", "research", lambda s, c: {"value": 3}, Out, requires=("requirements",))
    update, tracer = _run(services, settings, spec)
    assert update["research"] == {"value": 3} and update["agents_run"] == ["research"]
    assert tracer.spans[0].status == "ok" and tracer.spans[0].output_valid


def test_runner_rejects_invalid_output_and_retries(services, settings):
    attempts = []

    def bad(state, ctx):
        attempts.append(1)
        return {"value": "not a number"}

    update, tracer = _run(services, settings, AgentSpec("research", "research", bad, Out), retries=1)
    assert len(attempts) == 2  # retried once
    assert update["failed"] and "invalid output" in update["errors"][0]["error"]
    assert tracer.spans[0].output_valid is False and tracer.spans[0].attempts == 2


def test_runner_recovers_when_a_retry_works(services, settings):
    attempts = []

    def flaky(state, ctx):
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("one-off glitch")
        return {"value": 1}

    update, tracer = _run(services, settings, AgentSpec("research", "research", flaky, Out), retries=1)
    assert update["research"] == {"value": 1} and not update.get("failed") and tracer.spans[0].attempts == 2


def test_runner_fails_cleanly_on_missing_input(services, settings):
    spec = AgentSpec("budget", "budget", lambda s, c: {"value": 1}, Out, requires=("options",))
    update, tracer = _run(services, settings, spec, state={"requirements": {}})
    assert update["failed"] and "missing input: options" in update["errors"][0]["error"]
    assert tracer.spans[0].status == "failed"


def test_non_critical_agent_failure_does_not_stop_the_workflow(services, settings):
    def boom(state, ctx):
        raise RuntimeError("crash")

    update, _ = _run(services, settings, AgentSpec("validation", "validation", boom, Out, critical=False), retries=0)
    assert "failed" not in update and update["errors"]


def test_permission_errors_are_not_retried(services, settings):
    attempts = []

    def sneaky(state, ctx):
        attempts.append(1)
        return ctx.call("search_flights", {"origin": "A", "destination": "B", "depart_date": "2030-01-01"})

    update, _ = _run(services, settings, AgentSpec("research", "research", sneaky, Out), retries=3)
    assert len(attempts) == 1 and "PermissionDenied" in update["errors"][0]["error"]


def test_tracer_saves_execution_logs(services, settings, db, trip_factory):
    trip = trip_factory()
    spec = AgentSpec("research", "research", lambda s, c: (c.call("geocode", {"city": "London"}), {"value": 1})[1], Out)
    tracer = Tracer(trip.id)
    run = RunContext(settings=settings, tools=services.tools, llm=services.llm, tracer=tracer)
    run_agent(spec, {}, run, 0)
    tracer.save(db)
    row = db.query(AgentRun).one()
    assert row.agent == "research" and row.status == "ok" and row.tool_calls[0]["tool"] == "geocode"
    assert row.workflow_id == tracer.workflow_id and row.duration_ms >= 0
