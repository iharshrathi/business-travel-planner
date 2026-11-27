"""Flight and Hotel Comparison Agent: searches options, ranks them, explains why.

Scores are simple and visible (price, time, stops / price, rating, distance) so a business user can
see why an option ranks where it does. Options that break company policy are ranked down, not hidden.
"""
from ..domain import ComparisonOutput, FlightOption, HotelOption, ResearchOutput, TransferEstimate, TripRequirements
from ..harness.context import AgentContext
from ..planning_utils import stays
from ..policy import POLICY

LONG_TRANSFER_KM = 600  # beyond this we assume a flight between cities


def _norm(value: float, values: list[float]) -> float:
    """0 = best (lowest) ... 1 = worst (highest)."""
    lo, hi = min(values), max(values)
    return 0.0 if hi == lo else (value - lo) / (hi - lo)


def _hours(minutes: int) -> str:
    return f"{minutes // 60}h {minutes % 60:02d}m"


def rank_flights(options: list[FlightOption]) -> list[FlightOption]:
    prices = [o.price_per_person for o in options]
    times = [o.duration_min for o in options]
    for o in options:
        cost = 0.5 * _norm(o.price_per_person, prices) + 0.3 * _norm(o.duration_min, times) + 0.2 * min(o.stops, 2) / 2
        o.score = round(1 - cost - (0.5 if not o.policy_ok else 0), 3)
    cheapest, fastest = min(options, key=lambda o: o.price_per_person), min(options, key=lambda o: o.duration_min)
    ranked = sorted(options, key=lambda o: -o.score)
    for i, o in enumerate(ranked, start=1):
        o.rank = i
        o.labels = [label for label, hit in (("Best value", i == 1), ("Cheapest", o is cheapest),
                                             ("Fastest", o is fastest)) if hit]
        stops = "direct" if o.stops == 0 else f"{o.stops} stop"
        o.why = f"{o.airline}, {stops}, {_hours(o.duration_min)}, ${o.price_per_person:,.0f} per person."
        if not o.policy_ok:
            o.why += " Not allowed by policy: business class needs a flight of 6 hours or more."
    return ranked


def rank_hotels(options: list[HotelOption], min_stars: int) -> list[HotelOption]:
    prices = [o.price_per_night for o in options]
    dists = [o.distance_to_centre_km for o in options]
    for o in options:
        rating = o.rating / 5 if o.rating else 0.5  # unknown rating counts as neutral
        score = 0.45 * (1 - _norm(o.price_per_night, prices)) + 0.35 * rating + 0.2 * (1 - _norm(o.distance_to_centre_km, dists))
        if o.stars and o.stars < min_stars:
            score -= 0.3  # below the traveller's preferred star level
        if not o.policy_ok:
            score -= 0.5  # over the company rate cap
        o.score = round(score, 3)
    cheapest = min(options, key=lambda o: o.price_per_night)
    closest = min(options, key=lambda o: o.distance_to_centre_km)
    best_rated = max(options, key=lambda o: o.rating)
    ranked = sorted(options, key=lambda o: -o.score)
    for i, o in enumerate(ranked, start=1):
        o.rank = i
        o.labels = [label for label, hit in (("Best value", i == 1), ("Cheapest", o is cheapest),
                                             ("Closest to centre", o is closest), ("Best rated", o is best_rated)) if hit]
        stars = f"{o.stars}-star, " if o.stars else ""
        o.why = f"{stars}${o.price_per_night:,.0f} per night, {o.distance_to_centre_km} km from the centre."
        if not o.policy_ok:
            o.why += " Over the company nightly rate cap."
        elif o.stars and o.stars < min_stars:
            o.why += f" Below your preferred {min_stars}-star level."
    return ranked


def run(state: dict, ctx: AgentContext) -> ComparisonOutput:
    req = TripRequirements(**state["requirements"])
    research = ResearchOutput(**state["research"])
    stay_list = stays(req)
    coords = {b.city: (b.lat, b.lon) for b in research.destinations}

    def flights(origin: str, destination: str, day) -> list[FlightOption]:
        result = ctx.call("search_flights", {"origin": origin, "destination": destination, "depart_date": day,
                                             "travellers": req.travellers, "cabin": req.preferences.cabin})
        return [FlightOption(**f) for f in result.data]

    outbound = rank_flights(flights(req.origin, req.destinations[0], req.start_date))
    inbound = rank_flights(flights(req.destinations[-1], req.origin, req.end_date))

    hotels = {}
    for stay in stay_list:
        result = ctx.call("search_hotels", {"city": stay.city, "check_in": stay.check_in,
                                            "check_out": stay.check_out, "travellers": req.travellers})
        hotels[stay.city] = rank_hotels([HotelOption(**h) for h in result.data], req.preferences.hotel_min_stars)

    transfers = []
    for a, b in zip(req.destinations, req.destinations[1:]):
        leg = ctx.call("travel_time", {"from_lat": coords[a][0], "from_lon": coords[a][1],
                                       "to_lat": coords[b][0], "to_lon": coords[b][1], "mode": "intercity"}).data
        km, minutes = leg["distance_km"], leg["minutes"]
        note = "Estimate by road/rail based on distance, not a quote."
        per_person = round(km * POLICY["ground_transfer_per_km"], 2)
        if km > LONG_TRANSFER_KM:  # too far to drive: assume a short flight
            minutes, per_person = int(km / 700 * 60) + 150, round(60 + 0.1 * km, 2)
            note = "Estimate for a short flight (long distance), not a quote."
        transfers.append(TransferEstimate(from_city=a, to_city=b, distance_km=km, duration_min=minutes,
                                          price_per_person=per_person, total_price=round(per_person * req.travellers, 2),
                                          note=note))

    best_out, best_in = outbound[0], inbound[0]
    summary = ctx.write_text(
        "Summarise in 2 sentences the best flight and hotel choices for a business trip. Facts: "
        f"outbound={best_out.why} return={best_in.why} hotels="
        f"{ {c: h[0].name + ' ' + h[0].why for c, h in hotels.items()} }",
        f"Best-value outbound: {best_out.why} Best-value return: {best_in.why} "
        + " ".join(f"{city}: {h[0].name} ({h[0].why})" for city, h in hotels.items()))
    return ComparisonOutput(outbound=outbound, inbound=inbound, hotels=hotels, transfers=transfers, summary=summary)
