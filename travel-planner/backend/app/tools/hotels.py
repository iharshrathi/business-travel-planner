"""Hotel search. Live: Amadeus (needs credentials). Offline: labelled SAMPLE hotels, never real availability."""
from datetime import date

from pydantic import BaseModel

from ..config import Settings
from ..domain import HotelOption
from ..harness.errors import ToolNotFound
from ..harness.tools import ToolResult, ToolSpec
from ..policy import hotel_cap
from .amadeus import amadeus_get, city_code
from .catalogue import PROVIDER_MOCK, _load, find_city, haversine_km, slug, stable_number


class HotelsIn(BaseModel):
    city: str
    check_in: date
    check_out: date
    travellers: int = 1  # one room per traveller (company policy)


# (name, stars, base nightly rate in USD, guest rating)
SAMPLE_HOTELS = [
    ("Budget Stay", 2, 70, 3.9),
    ("Business Inn", 3, 115, 4.1),
    ("City Plaza Hotel", 4, 175, 4.4),
    ("Riverside Suites", 4, 195, 4.5),
    ("Grand Palace Hotel", 5, 310, 4.7),
]


def hotels_offline(args: HotelsIn) -> ToolResult:
    rec = find_city(args.city)
    nights = (args.check_out - args.check_in).days
    options = []
    for i, (name, stars, base, rating) in enumerate(SAMPLE_HOTELS, start=1):
        jitter = stable_number(rec["name"], name, args.check_in)
        nightly = round(base * rec["price_index"] * (0.92 + 0.16 * jitter))
        lat = rec["lat"] + (stable_number(name, "lat") - 0.5) * 0.05
        lon = rec["lon"] + (stable_number(name, "lon") - 0.5) * 0.05
        options.append(HotelOption(
            id=f"mock-{slug(rec['name'])}-{args.check_in.isoformat()}-{i}", name=f"{rec['name']} {name}",
            city=rec["name"], stars=stars, rating=rating, price_per_night=nightly, nights=nights,
            rooms=args.travellers, total_price=nightly * nights * args.travellers, lat=lat, lon=lon,
            distance_to_centre_km=round(haversine_km(lat, lon, rec["lat"], rec["lon"]), 1),
            policy_ok=nightly <= hotel_cap(rec["tier"]), source="mock", provider=PROVIDER_MOCK,
        ).model_dump(mode="json"))
    return ToolResult(data=options, source="mock", provider=PROVIDER_MOCK,
                      note="SAMPLE hotels for planning. Not real rates or availability.")


def make_hotels_live(settings: Settings):
    def live(args: HotelsIn) -> ToolResult:
        known = _load().get(args.city.title(), {})
        code = city_code(settings, args.city, known.get("iata"))
        listing = amadeus_get(settings, "/v1/reference-data/locations/hotels/by-city", {"cityCode": code})
        ids = [h["hotelId"] for h in listing.get("data", [])[:20]]
        if not ids:
            raise ToolNotFound(f"no hotels listed for {args.city}")
        body = amadeus_get(settings, "/v3/shopping/hotel-offers", {
            "hotelIds": ",".join(ids), "adults": 1, "roomQuantity": args.travellers,
            "checkInDate": args.check_in.isoformat(), "checkOutDate": args.check_out.isoformat(),
            "currency": "USD"})
        nights = (args.check_out - args.check_in).days
        centre_lat, centre_lon = known.get("lat"), known.get("lon")
        tier = known.get("tier", "standard")
        options = []
        for item in body.get("data", []):
            if not item.get("offers"):
                continue
            hotel, total = item["hotel"], float(item["offers"][0]["price"]["total"])
            lat, lon = hotel.get("latitude", 0.0), hotel.get("longitude", 0.0)
            nightly = round(total / max(nights, 1) / max(args.travellers, 1), 2)
            options.append(HotelOption(
                id=f"amadeus-{item['hotel']['hotelId']}-{args.check_in.isoformat()}", name=hotel["name"].title(),
                city=args.city, stars=0, rating=0.0,  # this API does not return stars/ratings: 0 = unknown
                price_per_night=nightly, nights=nights, rooms=args.travellers, total_price=round(total, 2),
                lat=lat, lon=lon,
                distance_to_centre_km=round(haversine_km(lat, lon, centre_lat, centre_lon), 1) if centre_lat else 0.0,
                policy_ok=nightly <= hotel_cap(tier), source="live", provider="Amadeus").model_dump(mode="json"))
        if not options:
            raise ToolNotFound("no hotel offers available for these dates")
        return ToolResult(data=options, source="live", provider="Amadeus",
                          note="Star rating and guest score are not provided by this API (shown as unknown).")
    return live


def hotels_spec(settings: Settings) -> ToolSpec:
    return ToolSpec("search_hotels", "Search hotels", HotelsIn, hotels_offline, make_hotels_live(settings),
                    live_enabled=lambda: settings.has_amadeus)
