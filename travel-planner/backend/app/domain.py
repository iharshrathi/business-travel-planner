"""Data shapes shared by agents, tools, database JSON columns and the API.

Every agent returns one of these models, so outputs are always structured JSON
and are validated before the next agent uses them.
"""
import re
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator

# Where a piece of data came from. The UI shows this next to every price and fact.
#   live            - a real provider API answered
#   mock            - sample data from a development adapter (NOT real availability)
#   computed        - calculated by us (e.g. straight-line distance)
#   knowledge_base  - retrieved from our curated documents (RAG), not live
Source = Literal["live", "mock", "computed", "knowledge_base"]

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"

# Common alternative spellings -> the name we use everywhere.
CITY_ALIASES = {
    "nyc": "New York", "new york city": "New York", "ny": "New York",
    "bombay": "Mumbai", "sg": "Singapore",
}


def normalise_city(name: str) -> str:
    cleaned = " ".join(name.strip().split())
    return CITY_ALIASES.get(cleaned.lower(), cleaned.title())


# ---------------------------------------------------------------- trip requirements
class Preferences(BaseModel):
    hotel_min_stars: int = Field(3, ge=1, le=5)
    cabin: Literal["economy", "premium_economy", "business"] = "economy"
    pace: Literal["relaxed", "balanced", "packed"] = "balanced"
    interests: list[str] = Field(default_factory=list)


class Meeting(BaseModel):
    """A fixed commitment (client meeting, workshop). The itinerary plans around it."""

    title: str = Field(min_length=1, max_length=120)
    day: date
    start: str = Field(pattern=HHMM)
    end: str = Field(pattern=HHMM)
    city: Optional[str] = None

    @model_validator(mode="after")
    def _start_before_end(self):
        if self.start >= self.end:
            raise ValueError("meeting must end after it starts")
        return self


class TripRequirements(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    purpose: str = "Business trip"
    cost_centre: str = ""
    origin: str = Field(min_length=2)
    destinations: list[str] = Field(min_length=1, max_length=4)
    start_date: date
    end_date: date
    travellers: int = Field(1, ge=1, le=20)
    budget_total: float = Field(gt=0, le=10_000_000)
    preferences: Preferences = Field(default_factory=Preferences)
    meetings: list[Meeting] = Field(default_factory=list)
    # Standing wishes from the user, kept so later replans respect them.
    avoid_places: list[str] = Field(default_factory=list)  # e.g. "Tower of London"
    must_visit: list[str] = Field(default_factory=list)

    @field_validator("origin")
    @classmethod
    def _clean_origin(cls, v: str) -> str:
        return normalise_city(v)

    @field_validator("destinations")
    @classmethod
    def _clean_destinations(cls, v: list[str]) -> list[str]:
        cleaned = [normalise_city(c) for c in v if c and c.strip()]
        if not cleaned:
            raise ValueError("at least one destination is required")
        if len({c.lower() for c in cleaned}) != len(cleaned):
            raise ValueError("destinations must be different cities")
        return cleaned

    @model_validator(mode="after")
    def _check_dates_and_places(self):
        if self.end_date <= self.start_date:
            raise ValueError("end_date must be after start_date (at least one night)")
        nights = (self.end_date - self.start_date).days
        if nights > 30:
            raise ValueError("trips longer than 30 nights are not supported")
        if nights < len(self.destinations):
            raise ValueError("need at least one night per destination")
        if self.origin.lower() in {d.lower() for d in self.destinations}:
            raise ValueError("origin and destination must be different cities")
        for m in self.meetings:
            if not (self.start_date <= m.day <= self.end_date):
                raise ValueError(f"meeting '{m.title}' is outside the trip dates")
        return self

    def ensure_future_dates(self, today: date | None = None) -> None:
        if self.start_date < (today or date.today()):
            raise ValueError("start_date is in the past")


# ---------------------------------------------------------------- research
class GeoPoint(BaseModel):
    city: str
    country: str = ""
    lat: float
    lon: float
    source: Source
    provider: str = ""


class WeatherDay(BaseModel):
    date: date
    temp_max_c: float
    temp_min_c: float
    rain_probability: int = Field(ge=0, le=100)
    summary: str


class Place(BaseModel):
    id: str
    name: str
    city: str
    category: str
    tags: list[str] = Field(default_factory=list)
    indoor: bool = True
    lat: float
    lon: float
    open: str = Field(pattern=HHMM)
    close: str = Field(pattern=HHMM)
    closed_days: list[int] = Field(default_factory=list)  # 0 = Monday
    duration_min: int = 90
    cost_pp: float = 0.0
    rating: float = 4.0
    source: Source
    provider: str = ""


class KnowledgeSnippet(BaseModel):
    text: str
    doc: str
    section: str
    kind: str
    destination: str = ""
    score: float = 0.0
    source: Source = "knowledge_base"


class DestinationBrief(BaseModel):
    city: str
    country: str = ""
    lat: float
    lon: float
    geo_source: Source
    weather: list[WeatherDay] = Field(default_factory=list)
    weather_source: Source = "mock"
    weather_provider: str = ""
    weather_note: str = ""
    places: list[Place] = Field(default_factory=list)
    places_source: Source = "mock"
    knowledge: list[KnowledgeSnippet] = Field(default_factory=list)
    summary: str = ""


class ResearchOutput(BaseModel):
    origin: GeoPoint
    destinations: list[DestinationBrief]
    policy: list[KnowledgeSnippet] = Field(default_factory=list)  # company policy excerpts (knowledge base)


# ---------------------------------------------------------------- flights and hotels
class FlightOption(BaseModel):
    id: str
    airline: str
    origin: str
    destination: str
    depart: str  # "YYYY-MM-DDTHH:MM" local time at the departure airport
    arrive: str  # local time at the arrival airport
    duration_min: int
    stops: int
    cabin: str
    price_per_person: float
    total_price: float
    policy_ok: bool = True
    source: Source
    provider: str = ""
    # filled in by the Comparison agent
    rank: int = 0
    score: float = 0.0
    labels: list[str] = Field(default_factory=list)
    why: str = ""


class HotelOption(BaseModel):
    id: str
    name: str
    city: str
    stars: int
    rating: float
    price_per_night: float
    nights: int
    rooms: int
    total_price: float
    lat: float
    lon: float
    distance_to_centre_km: float
    policy_ok: bool = True
    source: Source
    provider: str = ""
    rank: int = 0
    score: float = 0.0
    labels: list[str] = Field(default_factory=list)
    why: str = ""


class TransferEstimate(BaseModel):
    from_city: str
    to_city: str
    distance_km: float
    duration_min: int
    price_per_person: float
    total_price: float
    source: Source = "computed"
    note: str = "Estimate based on distance, not a quote."


class ComparisonOutput(BaseModel):
    outbound: list[FlightOption]
    inbound: list[FlightOption]
    hotels: dict[str, list[HotelOption]]
    transfers: list[TransferEstimate] = Field(default_factory=list)
    summary: str = ""


# ---------------------------------------------------------------- budget
class CostBreakdown(BaseModel):
    flights: float = 0.0
    transfers: float = 0.0
    lodging: float = 0.0
    meals: float = 0.0
    local_transport: float = 0.0
    activities: float = 0.0

    @computed_field
    @property
    def total(self) -> float:
        return round(self.flights + self.transfers + self.lodging + self.meals + self.local_transport + self.activities, 2)


class BudgetSelection(BaseModel):
    outbound_id: str
    inbound_id: str
    hotels: dict[str, str]  # city -> hotel id


class Alternative(BaseModel):
    title: str
    description: str
    saving: float
    new_total: float


class BudgetPlan(BaseModel):
    selection: BudgetSelection
    committed: CostBreakdown  # everything except activities
    activity_cap: float  # what the itinerary may spend on paid activities
    budget_total: float
    status: Literal["within_budget", "over_budget"]
    gap: float  # headroom if within budget, shortfall if over
    alternatives: list[Alternative] = Field(default_factory=list)
    explanation: str = ""


# ---------------------------------------------------------------- itinerary
class ItineraryBlock(BaseModel):
    kind: Literal["flight", "transfer", "meeting", "activity", "meal"]
    start: str = Field(pattern=HHMM)
    end: str = Field(pattern=HHMM)
    title: str
    detail: str = ""
    place_id: Optional[str] = None
    cost: float = 0.0
    travel_minutes: int = 0  # travel time from the previous block
    source: Optional[Source] = None


class ItineraryDay(BaseModel):
    day_number: int
    date: date
    city: str
    weather: str = ""
    blocks: list[ItineraryBlock] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ItineraryPlan(BaseModel):
    days: list[ItineraryDay]
    activities_cost: float = 0.0
    notes: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- validation
class ValidationIssue(BaseModel):
    code: str
    severity: Literal["error", "warning", "info"]
    message: str
    owner: Literal["itinerary", "budget", "comparison", "requirements", "data"] = "itinerary"
    day: Optional[int] = None


class ValidationCheck(BaseModel):
    name: str
    passed: bool
    detail: str = ""


class ValidationReport(BaseModel):
    passed: bool  # True when there are no errors (warnings are allowed)
    issues: list[ValidationIssue] = Field(default_factory=list)
    checks: list[ValidationCheck] = Field(default_factory=list)
    expenses: CostBreakdown
    within_budget: bool
    needs_manager_signoff: bool = False


# ---------------------------------------------------------------- assistant
class Intent(BaseModel):
    type: Literal[
        "change_budget", "add_destination", "replace_place", "change_dates",
        "change_travellers", "ask_question", "request_booking", "unknown",
    ]
    # budget
    budget_mode: Optional[Literal["set", "reduce_percent", "reduce_amount", "increase_percent", "increase_amount"]] = None
    value: Optional[float] = None
    # destinations / places
    city: Optional[str] = None
    old_place: Optional[str] = None
    new_place: Optional[str] = None
    # dates
    start_date: Optional[date] = None
    end_date: Optional[date] = None
    shift_days: Optional[int] = None
    # travellers
    travellers: Optional[int] = None
    travellers_delta: Optional[int] = None
    # question
    question: Optional[str] = None


class IntentList(BaseModel):
    intents: list[Intent]


class AssistantOutput(BaseModel):
    """What the Conversational Assistant decided to do with a user message."""

    requirements: dict  # the trip context after applying the user's changes
    start_from: Optional[Literal["research", "compare", "budget", "itinerary"]] = None  # None = no replanning
    edits: dict = Field(default_factory=dict)  # e.g. {"remove_places": [...], "add_places": [...]}
    changes: list[str] = Field(default_factory=list)  # plain-English list of what changed
    reply: str = ""  # answer or explanation for the user
    booking_requested: bool = False
    intents: list[str] = Field(default_factory=list)


def parse_hhmm(value: str) -> int:
    """'09:30' -> 570 minutes since midnight."""
    if not re.match(HHMM, value):
        raise ValueError(f"bad time: {value}")
    return int(value[:2]) * 60 + int(value[3:])


def fmt_hhmm(minutes: int) -> str:
    minutes = max(0, min(minutes, 24 * 60 - 1))
    return f"{minutes // 60:02d}:{minutes % 60:02d}"
