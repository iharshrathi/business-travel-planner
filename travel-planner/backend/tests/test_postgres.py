"""PostgreSQL-specific checks. Skipped unless TEST_DATABASE_URL points at a PostgreSQL database.

The whole suite also runs on PostgreSQL when that variable is set:
    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/travel_test pytest
"""
import os

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import ItineraryVersion, Trip
from app.workflow import service

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL", "").startswith("postgresql"),
                                reason="needs TEST_DATABASE_URL=postgresql://...")


def test_runs_on_postgresql(engine):
    assert engine.dialect.name == "postgresql"


def test_json_plan_round_trips_through_postgres(db, services, planned):
    version = db.get(ItineraryVersion, service.latest_version(db, planned.id).id)
    db.refresh(version)
    assert version.data["validation"]["expenses"]["total"] > 0
    assert isinstance(version.data["itinerary"]["days"][0]["blocks"], list)
    db.refresh(planned)
    assert planned.requirements["destinations"] == ["London"]


def test_one_version_number_per_trip_is_enforced_by_the_database(db, planned):
    db.add(ItineraryVersion(trip_id=planned.id, version=1, data={}))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_deleting_a_trip_removes_everything_that_belongs_to_it(db, services, planned):
    from app.models import AgentRun, Approval, Message, TripChange
    service.chat(db, services, planned, "reduce the budget by 10%")
    service.chat(db, services, planned, "book it")
    db.delete(db.get(Trip, planned.id))
    db.commit()
    for table in (ItineraryVersion, AgentRun, Message, TripChange, Approval):
        assert db.query(table).count() == 0, table.__name__
