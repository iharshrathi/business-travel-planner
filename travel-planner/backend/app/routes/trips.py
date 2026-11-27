"""Trips: create, view, edit, chat, and history."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import current_user, get_db, get_services, owned_trip
from ..domain import TripRequirements
from ..models import ItineraryVersion, Message, Trip, User
from ..schemas import ChatIn, TripDetail, TripSummary
from ..workflow import service
from ..workflow.service import Services
from .auth import save_default_preferences

router = APIRouter(prefix="/api/trips", tags=["trips"])


def trip_detail(db: Session, trip: Trip, message: str = "") -> TripDetail:
    version = service.latest_version(db, trip.id)
    return TripDetail(id=trip.id, title=trip.title, status=trip.status, current_version=trip.current_version,
                      requirements=trip.requirements, plan=version.data if version else None,
                      version_summary=version.summary if version else "", message=message)


@router.get("", response_model=list[TripSummary])
def list_trips(user: User = Depends(current_user), db: Session = Depends(get_db)):
    trips = db.scalars(select(Trip).where(Trip.user_id == user.id).order_by(Trip.updated_at.desc())).all()
    return [TripSummary(id=t.id, title=t.title, purpose=t.purpose, cost_centre=t.cost_centre, status=t.status,
                        current_version=t.current_version, destinations=t.requirements["destinations"],
                        start_date=t.requirements["start_date"], end_date=t.requirements["end_date"],
                        updated_at=t.updated_at) for t in trips]


@router.post("", response_model=TripDetail, status_code=201)
def create_trip(body: TripRequirements, user: User = Depends(current_user), db: Session = Depends(get_db),
                services: Services = Depends(get_services)):
    try:
        body.ensure_future_dates()
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    trip = Trip(user_id=user.id, title=body.title, purpose=body.purpose, cost_centre=body.cost_centre,
                requirements=body.model_dump(mode="json"), status="draft")
    db.add(trip)
    db.commit()
    save_default_preferences(db, user.id, body.preferences)  # remembered for the next trip form
    result = service.plan_trip(db, services, trip)
    return trip_detail(db, trip, result.reply)


@router.get("/{trip_id}", response_model=TripDetail)
def get_trip(trip: Trip = Depends(owned_trip), db: Session = Depends(get_db)):
    return trip_detail(db, trip)


@router.put("/{trip_id}", response_model=TripDetail)
def edit_trip(body: TripRequirements, trip: Trip = Depends(owned_trip), db: Session = Depends(get_db),
              services: Services = Depends(get_services)):
    """Edit the trip form. Only the stages affected by the change are re-run."""
    new = body.model_dump(mode="json")
    stage = service.stage_for_changes(trip.requirements, new)
    if stage is None:  # only labels changed
        trip.requirements, trip.title, trip.purpose, trip.cost_centre = new, body.title, body.purpose, body.cost_centre
        db.commit()
        return trip_detail(db, trip, "Saved. No replanning was needed.")
    if stage == "research":
        try:
            body.ensure_future_dates()
        except ValueError as exc:
            raise HTTPException(422, str(exc))
    trip.purpose, trip.cost_centre = body.purpose, body.cost_centre
    result = service.change_trip(db, services, trip, new, stage)
    return trip_detail(db, trip, result.reply)


@router.post("/{trip_id}/chat")
def chat(body: ChatIn, trip: Trip = Depends(owned_trip), db: Session = Depends(get_db),
         services: Services = Depends(get_services)):
    result = service.chat(db, services, trip, body.message)
    return {"reply": result.reply, "replanned": result.replanned, "agents_rerun": result.agents_rerun,
            "approval_id": result.approval_id, "trip": trip_detail(db, trip).model_dump(mode="json")}


@router.delete("/{trip_id}", status_code=204)
def delete_trip(trip: Trip = Depends(owned_trip), db: Session = Depends(get_db)):
    db.delete(trip)
    db.commit()


@router.get("/{trip_id}/messages")
def messages(trip: Trip = Depends(owned_trip), db: Session = Depends(get_db)):
    rows = db.scalars(select(Message).where(Message.trip_id == trip.id).order_by(Message.id)).all()
    return [{"id": m.id, "role": m.role, "content": m.content, "meta": m.meta, "created_at": m.created_at} for m in rows]


@router.get("/{trip_id}/versions")
def versions(trip: Trip = Depends(owned_trip), db: Session = Depends(get_db)):
    rows = db.scalars(select(ItineraryVersion).where(ItineraryVersion.trip_id == trip.id)
                      .order_by(ItineraryVersion.version.desc())).all()
    return [{"version": v.version, "summary": v.summary, "created_by": v.created_by, "created_at": v.created_at} for v in rows]


@router.get("/{trip_id}/versions/{number}", response_model=TripDetail)
def version_detail(number: int, trip: Trip = Depends(owned_trip), db: Session = Depends(get_db)):
    row = db.scalars(select(ItineraryVersion).where(ItineraryVersion.trip_id == trip.id,
                                                    ItineraryVersion.version == number)).first()
    if row is None:
        raise HTTPException(404, "Version not found")
    return TripDetail(id=trip.id, title=trip.title, status=trip.status, current_version=number,
                      requirements=trip.requirements, plan=row.data, version_summary=row.summary)
