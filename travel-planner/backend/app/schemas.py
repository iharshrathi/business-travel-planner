"""Request/response shapes for the API (trip requirements come from domain.py)."""
import re
from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from .domain import Preferences


class RegisterIn(BaseModel):
    email: str
    name: str = Field(min_length=1, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    company: str = Field("", max_length=120)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", v):
            raise ValueError("enter a valid email address")
        return v


class LoginIn(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    company: str


class TokenOut(BaseModel):
    access_token: str
    user: UserOut


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("message cannot be empty")
        return v.strip()


class DecisionIn(BaseModel):
    approve: bool
    note: str = Field("", max_length=500)
    acknowledge_sample_data: bool = False  # required when the plan uses sample (mock) prices


class PreferencesIn(BaseModel):
    defaults: Preferences


class TripSummary(BaseModel):
    id: int
    title: str
    purpose: str
    cost_centre: str
    status: str
    current_version: int
    destinations: list[str]
    start_date: str
    end_date: str
    updated_at: datetime


class TripDetail(BaseModel):
    id: int
    title: str
    status: str
    current_version: int
    requirements: dict
    plan: Optional[dict[str, Any]] = None
    version_summary: str = ""
    message: str = ""  # what the system says about the last action
