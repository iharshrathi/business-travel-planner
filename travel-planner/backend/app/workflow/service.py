"""Glue between the API, the database and the LangGraph workflow.

Everything that reads or writes trip data for the agents lives here, so routes stay thin
and agents never touch the database.
"""
import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import Settings
from ..domain import TripRequirements
from ..harness.context import RunContext
from ..harness.tools import ToolRegistry
from ..harness.tracing import Tracer
from ..llm import LLMClient
from ..models import Approval, ItineraryVersion, Message, Trip, TripChange
from .graph import run_workflow

log = logging.getLogger("travel.workflow")

AGENT_LABELS = {
    "assistant": "Conversational Assistant", "research": "Travel Research", "comparison": "Flight & Hotel Comparison",
    "budget": "Budget Optimisation", "itinerary": "Itinerary Planning", "validation": "Validation",
}
PLAN_KEYS = ("research", "options", "budget", "itinerary", "validation")


@dataclass
class Services:
    """Long-lived objects created once at startup."""

    settings: Settings
    tools: ToolRegistry
    llm: LLMClient


@dataclass
class WorkflowResult:
    reply: str
    replanned: bool
    agents_rerun: list
    version: int
    failed: bool
    approval_id: int | None = None


# ---------------------------------------------------------------- reading trip data
def latest_version(db: Session, trip_id: int) -> ItineraryVersion | None:
    return db.scalars(select(ItineraryVersion).where(ItineraryVersion.trip_id == trip_id)
                      .order_by(ItineraryVersion.version.desc())).first()


def recent_history(db: Session, trip_id: int, limit: int = 8) -> list[dict]:
    rows = db.scalars(select(Message).where(Message.trip_id == trip_id).order_by(Message.id.desc()).limit(limit)).all()
    return [{"role": m.role, "content": m.content} for m in reversed(rows)]


def _initial_state(db: Session, trip: Trip) -> dict:
    """Load the trip context and the latest plan so the agents can continue where they left off."""
    state: dict = {"trip_id": trip.id, "requirements": trip.requirements, "history": recent_history(db, trip.id)}
    version = latest_version(db, trip.id)
    if version:
        state.update({k: version.data[k] for k in PLAN_KEYS if version.data.get(k)})
    return state


# ---------------------------------------------------------------- running the workflow
def _run(services: Services, state: dict, trip_id: int) -> tuple[dict, Tracer]:
    tracer = Tracer(trip_id)
    run = RunContext(settings=services.settings, tools=services.tools, llm=services.llm, tracer=tracer)
    return run_workflow(state, run), tracer


def plan_trip(db: Session, services: Services, trip: Trip) -> WorkflowResult:
    """First-time planning for a new trip."""
    state = {"trip_id": trip.id, "requirements": trip.requirements, "start_from": "research"}
    final, tracer = _run(services, state, trip.id)
    return _finish(db, services, trip, final, tracer, created_by="planner", request_text="Initial plan", is_chat=False)


def change_trip(db: Session, services: Services, trip: Trip, new_requirements: dict, start_from: str,
                request_text: str = "Edited in the trip form") -> WorkflowResult:
    """A structured edit (form): replan from the stage the change affects."""
    state = _initial_state(db, trip)
    state.update(requirements=new_requirements, start_from=start_from)
    final, tracer = _run(services, state, trip.id)
    return _finish(db, services, trip, final, tracer, created_by="form_edit", request_text=request_text, is_chat=False)


def chat(db: Session, services: Services, trip: Trip, text: str) -> WorkflowResult:
    """A chat message: the assistant decides whether to answer, replan or prepare a booking request."""
    state = _initial_state(db, trip)
    state["message"] = text
    db.add(Message(trip_id=trip.id, role="user", content=text))
    db.commit()
    final, tracer = _run(services, state, trip.id)
    return _finish(db, services, trip, final, tracer, created_by="assistant", request_text=text, is_chat=True)


# ---------------------------------------------------------------- saving the outcome
def _finish(db: Session, services: Services, trip: Trip, final: dict, tracer: Tracer, created_by: str,
            request_text: str, is_chat: bool) -> WorkflowResult:
    tracer.save(db)  # execution logs are kept even when the workflow fails
    assistant_out = final.get("assistant") or {}
    ran = [a for a in tracer.agents_ok() if a != "assistant"]
    replanned = bool(ran) and not final.get("failed")
    reply = assistant_out.get("reply", "")
    approval_id = None

    if final.get("failed"):
        problem = "; ".join(e["error"].split(": ", 1)[-1] for e in final.get("errors", []))
        if not final.get("assistant") and is_chat:
            reply = "I could not understand that request right now. Your plan is unchanged."
        elif is_chat:
            reply = f"I could not apply that change: {problem} Your plan is unchanged."
        else:
            reply = f"I could not complete the plan: {problem}"
        if trip.current_version == 0:
            trip.status = "failed"
    elif replanned:
        trip.requirements = final["requirements"]
        trip.title = final["requirements"]["title"]
        version = _save_version(db, trip, final, created_by, tracer, request_text)
        reply = (reply + " " if reply else "") + _outcome(final, ran)
        trip.current_version = version.version
    if assistant_out.get("booking_requested"):
        approval_id, note = _create_booking_request(db, trip)
        reply = (reply + " " + note) if note else reply

    if not is_chat and not reply:
        reply = _outcome(final, ran) if replanned else "The plan could not be completed."
    if is_chat:
        db.add(Message(trip_id=trip.id, role="assistant", content=reply, meta={"agents_rerun": ran}))
    db.commit()
    return WorkflowResult(reply=reply, replanned=replanned, agents_rerun=ran, version=trip.current_version,
                          failed=bool(final.get("failed")), approval_id=approval_id)


def _save_version(db: Session, trip: Trip, final: dict, created_by: str, tracer: Tracer, request_text: str) -> ItineraryVersion:
    validation = final.get("validation")
    errors = [i for i in (validation or {}).get("issues", []) if i["severity"] == "error"]
    over = validation is not None and not validation["within_budget"]
    trip.status = "needs_attention" if (validation is None or errors or over) else "planned"
    data = {k: final[k] for k in PLAN_KEYS if final.get(k)}
    data.update(workflow_id=tracer.workflow_id, agents_run=tracer.agents_ok(), llm_mode=_llm_mode(tracer))
    number = trip.current_version + 1
    version = ItineraryVersion(trip_id=trip.id, version=number, data=data, created_by=created_by,
                               summary=_headline(final))
    db.add(version)
    if created_by != "planner":
        assistant_out = final.get("assistant") or {}
        db.add(TripChange(trip_id=trip.id, version=number, request_text=request_text,
                          changes=assistant_out.get("changes", [request_text]),
                          agents_rerun=[a for a in tracer.agents_ok() if a != "assistant"]))
    return version


def _llm_mode(tracer: Tracer) -> str:
    return "llm" if any(e.startswith("llm:") for s in tracer.spans for e in s.llm_events) else "rule-based"


def _headline(final: dict) -> str:
    v = final.get("validation")
    if not v:
        return "Plan created (not validated)"
    state = "within budget" if v["within_budget"] else "OVER budget"
    return f"Total ${v['expenses']['total']:,.0f} ({state})"


def _outcome(final: dict, ran: list) -> str:
    """One short paragraph describing the result of a (re)plan."""
    v = final.get("validation")
    path = " > ".join(AGENT_LABELS[a] for a in ran)
    text = f"Agents run: {path}."
    if v:
        total, budget = v["expenses"]["total"], final["requirements"]["budget_total"]
        text += (f" Estimated total ${total:,.2f} against a ${budget:,.2f} budget: "
                 + ("within budget." if v["within_budget"] else f"${total - budget:,.2f} over budget, see the alternatives."))
        errors = [i["message"] for i in v["issues"] if i["severity"] == "error"]
        if errors:
            text += " Please review: " + " ".join(errors[:3])
    else:
        text += " The plan could not be validated, so please review it carefully."
    notes = [n for n in final.get("itinerary", {}).get("notes", []) if n.startswith("Edit:")]
    return text + (" " + " ".join(n.removeprefix("Edit: ") for n in notes) if notes else "")


def _create_booking_request(db: Session, trip: Trip) -> tuple[int | None, str]:
    version = latest_version(db, trip.id)
    if not version or not version.data.get("validation"):
        return None, "There is no validated plan yet, so there is nothing to book."
    existing = db.scalars(select(Approval).where(Approval.trip_id == trip.id, Approval.status == "pending")).all()
    if any(a.payload.get("version") == version.version for a in existing):
        return existing[0].id, ""
    req = TripRequirements(**trip.requirements)
    validation = version.data["validation"]
    approval = Approval(trip_id=trip.id, action="booking_request", payload={
        "version": version.version, "title": trip.title, "cost_centre": trip.cost_centre,
        "destinations": req.destinations, "dates": f"{req.start_date} to {req.end_date}",
        "travellers": req.travellers, "estimated_total": validation["expenses"]["total"],
        "needs_manager_signoff": validation["needs_manager_signoff"],
        "sample_data": any(i["code"] == "SAMPLE_DATA" for i in validation["issues"]),
    })
    db.add(approval)
    db.flush()
    return approval.id, ""


# ---------------------------------------------------------------- which stage does a form edit affect?
def stage_for_changes(old: dict, new: dict) -> str | None:
    """Compare two requirement dicts and return the earliest workflow stage that must re-run (None = no replan)."""
    if any(old[k] != new[k] for k in ("origin", "destinations", "start_date", "end_date")):
        return "research"
    old_prefs, new_prefs = old["preferences"], new["preferences"]
    if old["travellers"] != new["travellers"] or old_prefs["cabin"] != new_prefs["cabin"] \
            or old_prefs["hotel_min_stars"] != new_prefs["hotel_min_stars"]:
        return "compare"
    if old["budget_total"] != new["budget_total"]:
        return "budget"
    if any(old[k] != new[k] for k in ("meetings", "avoid_places", "must_visit")) \
            or old_prefs["pace"] != new_prefs["pace"] or old_prefs["interests"] != new_prefs["interests"]:
        return "itinerary"
    return None
