"""Agent evaluation: metrics from the execution logs, plus an offline benchmark you can run any time.

Metrics
  task_completion_rate   agent runs that finished OK / all agent runs
  tool_call_success_rate tool calls that returned a result / all tool calls
  response_validity_rate agent outputs that passed schema validation / agent runs
  planning_accuracy      validation checks passed across the latest plans / checks run
Run the benchmark:  python -m app.evaluation
"""
import json
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AgentRun, ItineraryVersion, Trip


def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None


def evaluate(db: Session, user_id: int, trip_id: int | None = None) -> dict:
    trips = select(Trip.id).where(Trip.user_id == user_id)
    if trip_id:
        trips = trips.where(Trip.id == trip_id)
    ids = list(db.scalars(trips))
    runs = db.scalars(select(AgentRun).where(AgentRun.trip_id.in_(ids))).all() if ids else []

    tool_calls = [c for r in runs for c in r.tool_calls]
    per_agent = defaultdict(lambda: {"runs": 0, "ok": 0, "ms": 0.0})
    for r in runs:
        row = per_agent[r.agent]
        row["runs"] += 1
        row["ok"] += r.status == "ok"
        row["ms"] += r.duration_ms

    checks_total = checks_passed = plans = plans_valid = 0
    for trip in ids:
        latest = db.scalars(select(ItineraryVersion).where(ItineraryVersion.trip_id == trip)
                            .order_by(ItineraryVersion.version.desc())).first()
        report = latest.data.get("validation") if latest else None
        if report:
            plans += 1
            plans_valid += bool(report["passed"])
            checks_total += len(report["checks"])
            checks_passed += sum(c["passed"] for c in report["checks"])

    return {
        "agent_runs": len(runs),
        "task_completion_rate": _rate(sum(r.status == "ok" for r in runs), len(runs)),
        "tool_calls": len(tool_calls),
        "tool_call_success_rate": _rate(sum(c["ok"] for c in tool_calls), len(tool_calls)),
        "tool_calls_retried": sum(c.get("attempts", 1) > 1 for c in tool_calls),
        "tool_calls_using_fallback": sum(bool(c.get("fallback_used")) for c in tool_calls),
        "response_validity_rate": _rate(sum(r.output_valid for r in runs), len(runs)),
        "plans_checked": plans,
        "plans_passing_validation": _rate(plans_valid, plans),
        "planning_accuracy": _rate(checks_passed, checks_total),
        "by_agent": [{"agent": a, "runs": v["runs"], "success_rate": _rate(v["ok"], v["runs"]),
                      "avg_ms": round(v["ms"] / v["runs"], 1)} for a, v in sorted(per_agent.items())],
    }


# ---------------------------------------------------------------- offline benchmark
def _scenario_requirements(city: str, origin: str, budget: float, travellers: int = 1, extra: dict | None = None) -> dict:
    start = date.today() + timedelta(days=30)
    base = {"title": f"Benchmark {city}", "origin": origin, "destinations": [city], "start_date": start.isoformat(),
            "end_date": (start + timedelta(days=3)).isoformat(), "travellers": travellers, "budget_total": budget,
            "preferences": {"interests": ["history", "art"]}}
    return {**base, **(extra or {})}


def run_benchmark() -> dict:
    """Plan a set of sample trips and replan them, checking each expectation. Uses sample adapters only."""
    from .config import Settings
    from .database import create_tables, make_engine, make_session_factory
    from .llm import LLMClient
    from .models import User
    from .tools import build_registry
    from .workflow import service
    from .workflow.service import Services

    settings = Settings.from_env()
    settings.force_mock, settings.anthropic_api_key = True, ""
    engine = make_engine("sqlite://")
    create_tables(engine)
    db = make_session_factory(engine)()
    services = Services(settings, build_registry(settings), LLMClient(settings))
    user = User(email="bench@example.com", name="Benchmark", password_hash="x")
    db.add(user)
    db.commit()

    from .domain import TripRequirements

    results = []

    def expect(name: str, ok: bool, detail: str = "") -> None:
        results.append({"scenario": name, "passed": bool(ok), "detail": detail})

    def new_trip(req: dict) -> Trip:
        trip = Trip(user_id=user.id, title=req["title"], requirements=TripRequirements(**req).model_dump(mode="json"))
        db.add(trip)
        db.commit()
        return trip

    for city, origin, budget in [("London", "Mumbai", 6000), ("Paris", "London", 3500), ("Singapore", "Mumbai", 5000),
                                 ("New York", "London", 8000), ("Berlin", "Paris", 3000)]:
        trip = new_trip(_scenario_requirements(city, origin, budget))
        res = service.plan_trip(db, services, trip)
        report = service.latest_version(db, trip.id).data["validation"]
        expect(f"plan {origin}->{city}", not res.failed and report["passed"], f"status={trip.status}")

    tiny = new_trip(_scenario_requirements("New York", "Mumbai", 800))
    service.plan_trip(db, services, tiny)
    plan = service.latest_version(db, tiny.id).data
    expect("tiny budget gives alternatives", plan["budget"]["status"] == "over_budget" and plan["budget"]["alternatives"])

    trip = new_trip(_scenario_requirements("London", "Mumbai", 6000, travellers=2))
    service.plan_trip(db, services, trip)
    for message, expected_agents in [
        ("reduce the budget by 10%", ["budget", "itinerary", "validation"]),
        ("replace the Tower of London with Borough Market", ["itinerary", "validation"]),
        ("make it 3 travellers", ["comparison", "budget", "itinerary", "validation"]),
        ("add Paris", ["research", "comparison", "budget", "itinerary", "validation"]),
    ]:
        res = service.chat(db, services, trip, message)
        expect(f"replan: {message}", res.agents_rerun == expected_agents, f"ran {res.agents_rerun}")
    res = service.chat(db, services, trip, "add Atlantis")
    expect("unknown city leaves plan unchanged", res.failed and "Atlantis" not in trip.requirements["destinations"])

    passed = sum(r["passed"] for r in results)
    summary = {"scenarios": len(results), "passed": passed, "accuracy": round(passed / len(results), 3),
               "results": results, "metrics": evaluate(db, user.id)}
    db.close()
    return summary


if __name__ == "__main__":
    print(json.dumps(run_benchmark(), indent=2, default=str))
