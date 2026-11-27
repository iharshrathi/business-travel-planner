"""Flight search. Live: Amadeus (needs credentials). Offline: labelled SAMPLE flights, never real availability."""
import re
from datetime import date, datetime, timedelta

from pydantic import BaseModel

from ..config import Settings
from ..domain import FlightOption
from ..harness.errors import ToolNotFound
from ..harness.tools import ToolResult, ToolSpec
from ..policy import flight_is_compliant
from .amadeus import amadeus_get, city_code
from .catalogue import PROVIDER_MOCK, _load, find_city, haversine_km, slug, stable_number


class FlightsIn(BaseModel):
    origin: str
    destination: str
    depart_date: date
    travellers: int = 1
    cabin: str = "economy"


# (airline, stops, price multiplier, depart hour). Fictional carriers: this is sample data.
SAMPLE_FLIGHTS = [
    ("Aurora Air", 0, 1.20, 8),
    ("Meridian Airways", 1, 0.80, 6),
    ("Nimbus Air", 0, 1.00, 14),
    ("Vega Airlines", 1, 0.70, 11),
]
CABIN_MULTIPLIER = {"economy": 1.0, "premium_economy": 1.6, "business": 3.0}


def flights_offline(args: FlightsIn) -> ToolResult:
    o, d = find_city(args.origin), find_city(args.destination)
    km = haversine_km(o["lat"], o["lon"], d["lat"], d["lon"])
    base = 45 + 0.085 * km
    options = []
    for i, (airline, stops, price_mult, hour) in enumerate(SAMPLE_FLIGHTS, start=1):
        jitter = stable_number(o["name"], d["name"], args.depart_date, airline)
        per_person = round(base * price_mult * CABIN_MULTIPLIER.get(args.cabin, 1.0) * (0.9 + 0.2 * jitter))
        duration = int(km / 800 * 60 + 40 + stops * 100)
        depart = datetime.combine(args.depart_date, datetime.min.time()) + timedelta(hours=hour, minutes=15 * int(jitter * 4))
        # Times are local to each airport (winter offsets, daylight saving ignored), so the arrival
        # time is departure + flying time + the time-zone difference.
        arrive = depart + timedelta(minutes=duration) + timedelta(hours=d["utc"] - o["utc"])
        options.append(FlightOption(
            id=f"mock-{slug(o['name'])}-{slug(d['name'])}-{args.depart_date.isoformat()}-{i}",
            airline=airline, origin=o["name"], destination=d["name"],
            depart=depart.strftime("%Y-%m-%dT%H:%M"), arrive=arrive.strftime("%Y-%m-%dT%H:%M"),
            duration_min=duration, stops=stops, cabin=args.cabin, price_per_person=per_person,
            total_price=per_person * args.travellers, policy_ok=flight_is_compliant(args.cabin, duration),
            source="mock", provider=PROVIDER_MOCK).model_dump(mode="json"))
    return ToolResult(data=options, source="mock", provider=PROVIDER_MOCK,
                      note="SAMPLE flights for planning. Not real schedules, prices or availability. Times are local to each airport (approximate).")


def _minutes(iso_duration: str) -> int:
    m = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?", iso_duration or "")
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0) if m else 0


def make_flights_live(settings: Settings):
    def live(args: FlightsIn) -> ToolResult:
        known = lambda city: _load().get(city.title(), {}).get("iata")  # noqa: E731
        body = amadeus_get(settings, "/v2/shopping/flight-offers", {
            "originLocationCode": city_code(settings, args.origin, known(args.origin)),
            "destinationLocationCode": city_code(settings, args.destination, known(args.destination)),
            "departureDate": args.depart_date.isoformat(), "adults": args.travellers,
            "travelClass": args.cabin.upper(), "currencyCode": "USD", "max": 6})
        carriers = body.get("dictionaries", {}).get("carriers", {})
        options = []
        for offer in body.get("data", []):
            segments = offer["itineraries"][0]["segments"]
            total = float(offer["price"]["grandTotal"])
            duration = _minutes(offer["itineraries"][0].get("duration", ""))
            code = segments[0]["carrierCode"]
            options.append(FlightOption(
                id=f"amadeus-{offer['id']}-{args.depart_date.isoformat()}", airline=carriers.get(code, code),
                origin=args.origin, destination=args.destination,
                depart=segments[0]["departure"]["at"][:16], arrive=segments[-1]["arrival"]["at"][:16],
                duration_min=duration, stops=len(segments) - 1, cabin=args.cabin,
                price_per_person=round(total / args.travellers, 2), total_price=round(total, 2),
                policy_ok=flight_is_compliant(args.cabin, duration),
                source="live", provider="Amadeus").model_dump(mode="json"))
        if not options:
            raise ToolNotFound("no flights returned for this route and date")
        return ToolResult(data=options, source="live", provider="Amadeus",
                          note="Live offers can change before booking.")
    return live


def flights_spec(settings: Settings) -> ToolSpec:
    return ToolSpec("search_flights", "Search flights", FlightsIn, flights_offline, make_flights_live(settings),
                    live_enabled=lambda: settings.has_amadeus)
