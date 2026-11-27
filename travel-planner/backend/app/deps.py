"""FastAPI dependencies: database session, services, and the signed-in user."""
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .models import Trip, User
from .security import read_token
from .workflow.service import Services

bearer = HTTPBearer(auto_error=False)


def get_db(request: Request):
    db = request.app.state.session_factory()
    try:
        yield db
    finally:
        db.close()


def get_services(request: Request) -> Services:
    return request.app.state.services


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
                 db: Session = Depends(get_db), services: Services = Depends(get_services)) -> User:
    user_id = read_token(credentials.credentials, services.settings) if credentials else None
    user = db.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(401, "Please sign in")
    return user


def owned_trip(trip_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)) -> Trip:
    trip = db.get(Trip, trip_id)
    if trip is None or trip.user_id != user.id:  # same answer for "missing" and "not yours"
        raise HTTPException(404, "Trip not found")
    return trip
