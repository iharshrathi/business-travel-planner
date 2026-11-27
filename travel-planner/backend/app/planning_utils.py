"""Small helpers every agent uses to read a trip: nights, days, which city on which day."""
from dataclasses import dataclass
from datetime import date, timedelta

from .domain import TripRequirements, normalise_city  # noqa: F401  (re-exported)


@dataclass
class Stay:
    city: str
    check_in: date
    check_out: date
    nights: int


def total_nights(req: TripRequirements) -> int:
    return (req.end_date - req.start_date).days


def trip_days(req: TripRequirements) -> list[date]:
    return [req.start_date + timedelta(days=i) for i in range(total_nights(req) + 1)]


def stays(req: TripRequirements) -> list[Stay]:
    """Split the nights evenly across destinations (extra nights go to the first cities)."""
    n, k = total_nights(req), len(req.destinations)
    base, extra = divmod(n, k)
    result, cursor = [], req.start_date
    for i, city in enumerate(req.destinations):
        nights = base + (1 if i < extra else 0)
        result.append(Stay(city, cursor, cursor + timedelta(days=nights), nights))
        cursor += timedelta(days=nights)
    return result


def city_for_day(stay_list: list[Stay], day: date) -> str:
    for s in stay_list:
        if s.check_in <= day < s.check_out:
            return s.city
    return stay_list[-1].city  # departure day stays in the last city
