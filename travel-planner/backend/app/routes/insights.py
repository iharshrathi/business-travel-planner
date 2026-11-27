"""Transparency endpoints: agent execution logs, change history, evaluation metrics, data-source status."""
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import current_user, get_db, get_services, owned_trip
from ..evaluation import evaluate
from ..models import AgentRun, Trip, TripChange, User
from ..workflow.service import Services

router = APIRouter(prefix="/api", tags=["insights"])


@router.get("/trips/{trip_id}/runs")
def agent_runs(trip: Trip = Depends(owned_trip), db: Session = Depends(get_db)):
    """Execution trace: every agent run with its tool calls, retries, errors."""
    rows = db.scalars(select(AgentRun).where(AgentRun.trip_id == trip.id).order_by(AgentRun.id)).all()
    return [{"id": r.id, "workflow_id": r.workflow_id, "agent": r.agent, "status": r.status,
             "duration_ms": r.duration_ms, "attempts": r.attempts, "output_valid": r.output_valid,
             "tool_calls": r.tool_calls, "output_summary": r.output_summary, "error": r.error,
             "created_at": r.created_at} for r in rows]


@router.get("/trips/{trip_id}/changes")
def changes(trip: Trip = Depends(owned_trip), db: Session = Depends(get_db)):
    rows = db.scalars(select(TripChange).where(TripChange.trip_id == trip.id).order_by(TripChange.id.desc())).all()
    return [{"id": c.id, "version": c.version, "request": c.request_text, "changes": c.changes,
             "agents_rerun": c.agents_rerun, "approved_by_user": c.approved_by_user, "created_at": c.created_at}
            for c in rows]


@router.get("/trips/{trip_id}/evaluation")
def trip_evaluation(trip: Trip = Depends(owned_trip), user: User = Depends(current_user), db: Session = Depends(get_db)):
    return evaluate(db, user.id, trip.id)


@router.get("/evaluation")
def my_evaluation(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return evaluate(db, user.id)


@router.get("/system/status")
def system_status(services: Services = Depends(get_services)):
    """Which data sources are live and which are sample data. Shown in the UI so nobody mistakes one for the other."""
    s = services.settings
    live = lambda flag: "live" if flag and not s.force_mock else "sample"  # noqa: E731
    return {
        "company": s.company_name,
        "llm": services.llm.mode,
        "sources": {
            "flights": live(s.has_amadeus), "hotels": live(s.has_amadeus),
            "weather": live(s.weather_live), "places": live(bool(s.opentripmap_key)),
            "maps": "live" if s.ors_key and not s.force_mock else "computed",
            "knowledge_base": "curated (not live)",
        },
    }
