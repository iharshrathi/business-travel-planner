"""Company travel policy as numbers.

The same rules are written in plain language in app/knowledge/company_travel_policy.md
(that file is what the RAG system retrieves). A test checks both stay in step.
"""
from datetime import date

CURRENCY = "USD"

POLICY = {
    # Maximum hotel rate per room per night, by city tier.
    "hotel_cap_per_night": {"standard": 180, "high": 260},
    # Business class is only allowed for flights of this many minutes or longer.
    "business_class_min_minutes": 360,
    # Daily allowances per traveller.
    "meal_allowance_per_day": 60,
    "local_transport_per_day": 25,
    # Trips booked with less notice than this need manager sign-off.
    "min_advance_days": 7,
    # Trips above this total need manager sign-off before booking.
    "approval_threshold": 3000,
    # Share of the budget we try to keep free for activities and extras.
    "activity_reserve_share": 0.05,
    # Cost of ground transfers between cities, per person per km (estimate).
    "ground_transfer_per_km": 0.25,
}


def hotel_cap(tier: str) -> int:
    return POLICY["hotel_cap_per_night"].get(tier, POLICY["hotel_cap_per_night"]["standard"])


def flight_is_compliant(cabin: str, duration_min: int) -> bool:
    if cabin == "business":
        return duration_min >= POLICY["business_class_min_minutes"]
    return True


def daily_allowance_per_person() -> int:
    return POLICY["meal_allowance_per_day"] + POLICY["local_transport_per_day"]


def advance_days(start: date, today: date | None = None) -> int:
    return (start - (today or date.today())).days
