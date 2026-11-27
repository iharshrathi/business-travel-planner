"""Maps tools: geocode a city, and estimate travel time between two points."""
from typing import Literal

from pydantic import BaseModel

from ..config import Settings
from ..domain import GeoPoint
from ..harness.errors import ToolNotFound
from ..harness.tools import ToolResult, ToolSpec
from .catalogue import PROVIDER_MOCK, find_city, haversine_km
from .http import get_json


# ---------------------------------------------------------------- geocode
class GeocodeIn(BaseModel):
    city: str


def geocode_offline(args: GeocodeIn) -> ToolResult:
    rec = find_city(args.city)
    point = GeoPoint(city=rec["name"], country=rec["country"], lat=rec["lat"], lon=rec["lon"],
                     source="mock", provider=PROVIDER_MOCK)
    return ToolResult(data=point.model_dump(mode="json"), source="mock", provider=PROVIDER_MOCK,
                      note="Built-in reference coordinates.")


def geocode_live(args: GeocodeIn) -> ToolResult:
    """Open-Meteo geocoding (free, no API key)."""
    body = get_json("https://geocoding-api.open-meteo.com/v1/search",
                    {"name": args.city, "count": 1, "language": "en", "format": "json"})
    results = body.get("results") or []
    if not results:
        raise ToolNotFound(f"could not find a place called '{args.city}'")
    r = results[0]
    point = GeoPoint(city=r["name"], country=r.get("country", ""), lat=r["latitude"], lon=r["longitude"],
                     source="live", provider="Open-Meteo Geocoding")
    return ToolResult(data=point.model_dump(mode="json"), source="live", provider="Open-Meteo Geocoding")


# ---------------------------------------------------------------- travel time
class TravelTimeIn(BaseModel):
    from_lat: float
    from_lon: float
    to_lat: float
    to_lon: float
    mode: Literal["city", "intercity"] = "city"


def _estimate(args: TravelTimeIn) -> tuple[float, int]:
    straight = haversine_km(args.from_lat, args.from_lon, args.to_lat, args.to_lon)
    if args.mode == "intercity":
        km = straight * 1.25
        return km, int(km / 80 * 60) + 15  # ~80 km/h door to door
    km = straight * 1.3  # streets are not straight lines
    if km < 1.2:
        return km, max(3, int(km / 5 * 60))  # walking, 5 km/h
    return km, int(km / 20 * 60) + 6  # taxi / metro mix: 20 km/h average plus waiting


def travel_time_offline(args: TravelTimeIn) -> ToolResult:
    km, minutes = _estimate(args)
    return ToolResult(data={"distance_km": round(km, 2), "minutes": minutes}, source="computed",
                      provider="Straight-line distance x road factor",
                      note="Estimated from coordinates, not a routed journey.")


def make_travel_time_live(settings: Settings):
    def live(args: TravelTimeIn) -> ToolResult:
        """OpenRouteService driving directions."""
        body = get_json(
            "https://api.openrouteservice.org/v2/directions/driving-car",
            {"api_key": settings.ors_key, "start": f"{args.from_lon},{args.from_lat}",
             "end": f"{args.to_lon},{args.to_lat}"})
        summary = body["features"][0]["properties"]["summary"]
        return ToolResult(data={"distance_km": round(summary["distance"] / 1000, 2),
                                "minutes": int(summary["duration"] / 60) + 5},
                          source="live", provider="OpenRouteService")
    return live


def geocode_spec(settings: Settings) -> ToolSpec:
    return ToolSpec("geocode", "Find coordinates for a city", GeocodeIn, geocode_offline, geocode_live,
                    live_enabled=lambda: settings.weather_live and not settings.force_mock)


def travel_time_spec(settings: Settings) -> ToolSpec:
    return ToolSpec("travel_time", "Travel time between two points", TravelTimeIn, travel_time_offline,
                    make_travel_time_live(settings),
                    live_enabled=lambda: bool(settings.ors_key) and not settings.force_mock)
