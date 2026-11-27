"""Human approval for external actions. The user decides; the system never books by itself."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import current_user, get_db, get_services, owned_trip
from ..harness.errors import ApprovalRequired
from ..models import Approval, Trip, User
from ..schemas import DecisionIn
from ..workflow import service
from ..workflow.service import Services

router = APIRouter(prefix="/api", tags=["approvals"])


def _out(a: Approval) -> dict:
    return {"id": a.id, "trip_id": a.trip_id, "action": a.action, "status": a.status, "payload": a.payload,
            "decision_note": a.decision_note, "outcome": a.outcome, "created_at": a.created_at, "decided_at": a.decided_at}


@router.get("/trips/{trip_id}/approvals")
def list_approvals(trip: Trip = Depends(owned_trip), db: Session = Depends(get_db)):
    rows = db.scalars(select(Approval).where(Approval.trip_id == trip.id).order_by(Approval.id.desc())).all()
    return [_out(a) for a in rows]


@router.post("/trips/{trip_id}/approvals", status_code=201)
def request_booking(trip: Trip = Depends(owned_trip), db: Session = Depends(get_db)):
    """Create a booking request. This books nothing: it only asks the user to approve."""
    approval_id, note = service._create_booking_request(db, trip)
    if approval_id is None:
        raise HTTPException(409, note)
    db.commit()
    return _out(db.get(Approval, approval_id))


@router.post("/approvals/{approval_id}/decision")
def decide(approval_id: int, body: DecisionIn, user: User = Depends(current_user), db: Session = Depends(get_db),
           services: Services = Depends(get_services)):
    approval = db.get(Approval, approval_id)
    trip = db.get(Trip, approval.trip_id) if approval else None
    if not approval or trip.user_id != user.id:
        raise HTTPException(404, "Approval request not found")
    if approval.status != "pending":
        raise HTTPException(409, f"This request was already {approval.status}")
    if body.approve:
        if approval.payload.get("version") != trip.current_version:
            raise HTTPException(409, "The plan changed after this request was made. Create a new request.")
        if approval.payload.get("sample_data") and not body.acknowledge_sample_data:
            raise HTTPException(422, "This plan uses SAMPLE prices, not live availability. "
                                     "Tick the acknowledgement to continue.")
        try:
            result = services.tools.call("approval_service", "execute_booking",
                                         {"trip_id": trip.id, "summary": approval.payload}, approval_id=approval.id)
        except ApprovalRequired as exc:  # cannot happen here, but never skip the guard
            raise HTTPException(403, str(exc))
        approval.status, approval.outcome = "approved", result.data
    else:
        approval.status = "rejected"
    approval.decision_note, approval.decided_at = body.note, datetime.now(timezone.utc)
    db.commit()
    return _out(approval)
