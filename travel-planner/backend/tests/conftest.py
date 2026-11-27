"""Shared test setup. Tests never call real APIs: TRAVEL_FORCE_MOCK=1 turns every live adapter off."""
import os

os.environ["TRAVEL_FORCE_MOCK"] = "1"
os.environ["JWT_SECRET"] = "test-secret-that-is-long-enough-for-hs256"
os.environ.pop("ANTHROPIC_API_KEY", None)

from datetime import date, timedelta  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.database import create_tables, make_engine, make_session_factory  # noqa: E402
from app.domain import TripRequirements  # noqa: E402
from app.harness.context import AgentContext, RunContext  # noqa: E402
from app.harness.tracing import Tracer  # noqa: E402
from app.llm import LLMClient  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Trip, User  # noqa: E402
from app.rag.store import KnowledgeIndex  # noqa: E402
from app.tools import build_registry  # noqa: E402
from app.workflow.service import Services  # noqa: E402


def future(days: int) -> date:
    return date.today() + timedelta(days=days)


def trip_payload(**overrides) -> dict:
    """A valid London business trip (3 nights) with one client meeting on day 2."""
    start = future(30)
    payload = {
        "title": "London client workshop", "purpose": "Client workshop", "cost_centre": "CC-1042",
        "origin": "Mumbai", "destinations": ["London"],
        "start_date": start.isoformat(), "end_date": (start + timedelta(days=3)).isoformat(),
        "travellers": 2, "budget_total": 9000,
        "preferences": {"hotel_min_stars": 3, "cabin": "economy", "pace": "balanced", "interests": ["history", "art"]},
        "meetings": [{"title": "Client workshop", "day": (start + timedelta(days=1)).isoformat(),
                      "start": "10:00", "end": "13:00"}],
    }
    payload.update(overrides)
    return payload


@pytest.fixture(scope="session")
def knowledge():
    return KnowledgeIndex()


@pytest.fixture()
def settings():
    s = Settings.from_env()
    s.force_mock, s.anthropic_api_key = True, ""
    s.tool_retries, s.tool_timeout_s = 2, 1.0
    return s


@pytest.fixture()
def services(settings, knowledge):
    registry = build_registry(settings, knowledge)
    registry.backoff_s = 0.001  # keep retry tests fast
    return Services(settings, registry, LLMClient(settings))


@pytest.fixture()
def engine():
    engine = make_engine(os.environ.get("TEST_DATABASE_URL") or "sqlite://")
    if os.environ.get("TEST_DATABASE_URL"):  # real PostgreSQL: start every test from empty tables
        from app.database import Base
        Base.metadata.drop_all(engine)
    create_tables(engine)
    return engine


@pytest.fixture()
def db(engine):
    session = make_session_factory(engine)()
    yield session
    session.close()


@pytest.fixture()
def user(db):
    u = User(email="tester@example.com", name="Tester", password_hash="x")
    db.add(u)
    db.commit()
    return u


def make_trip(db, user, **overrides) -> Trip:
    req = TripRequirements(**trip_payload(**overrides))
    trip = Trip(user_id=user.id, title=req.title, requirements=req.model_dump(mode="json"))
    db.add(trip)
    db.commit()
    return trip


@pytest.fixture()
def trip_factory(db, user):
    return lambda **overrides: make_trip(db, user, **overrides)


@pytest.fixture()
def agent_ctx(services, settings):
    """Builds an AgentContext for calling one agent directly: agent_ctx('research')."""
    def build(agent: str, llm=None):
        tracer = Tracer(trip_id=0)
        run = RunContext(settings=settings, tools=services.tools, llm=llm or services.llm, tracer=tracer)
        return AgentContext(agent, run, tracer.start(agent))
    return build


@pytest.fixture()
def client(settings, services, engine):
    return TestClient(create_app(settings, services, engine))


@pytest.fixture()
def auth(client):
    """Registers a user and returns auth headers."""
    r = client.post("/api/auth/register", json={"email": "api@example.com", "name": "Api User",
                                               "password": "password123", "company": "Acme"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture()
def planned(db, services, trip_factory):
    """A trip that has already been planned (version 1)."""
    from app.workflow import service
    trip = trip_factory()
    service.plan_trip(db, services, trip)
    return trip
