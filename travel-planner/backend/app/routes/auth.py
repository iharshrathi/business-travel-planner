"""Registration, login, and saved travel preferences."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..deps import current_user, get_db, get_services
from ..domain import Preferences
from ..models import User, UserPreference
from ..schemas import LoginIn, PreferencesIn, RegisterIn, TokenOut, UserOut
from ..security import create_token, hash_password, verify_password
from ..workflow.service import Services

router = APIRouter(prefix="/api", tags=["account"])


def _user_out(user: User) -> UserOut:
    return UserOut(id=user.id, email=user.email, name=user.name, company=user.company)


@router.post("/auth/register", response_model=TokenOut, status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db), services: Services = Depends(get_services)):
    if db.scalars(select(User).where(User.email == body.email)).first():
        raise HTTPException(409, "An account with this email already exists")
    user = User(email=body.email, name=body.name, company=body.company, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    return TokenOut(access_token=create_token(user.id, services.settings), user=_user_out(user))


@router.post("/auth/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db), services: Services = Depends(get_services)):
    user = db.scalars(select(User).where(User.email == body.email.strip().lower())).first()
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password")
    return TokenOut(access_token=create_token(user.id, services.settings), user=_user_out(user))


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return _user_out(user)


@router.get("/preferences")
def get_preferences(user: User = Depends(current_user), db: Session = Depends(get_db)):
    row = db.scalars(select(UserPreference).where(UserPreference.user_id == user.id, UserPreference.key == "defaults")).first()
    return {"defaults": Preferences(**(row.value if row else {})).model_dump()}


@router.put("/preferences")
def save_preferences(body: PreferencesIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    save_default_preferences(db, user.id, body.defaults)
    return {"defaults": body.defaults.model_dump()}


def save_default_preferences(db: Session, user_id: int, prefs: Preferences) -> None:
    row = db.scalars(select(UserPreference).where(UserPreference.user_id == user_id, UserPreference.key == "defaults")).first()
    if row:
        row.value = prefs.model_dump()
    else:
        db.add(UserPreference(user_id=user_id, key="defaults", value=prefs.model_dump()))
    db.commit()
