"""Tourist attractions and local places. Live: OpenTripMap (needs a key). Offline: labelled sample places."""
from pydantic import BaseModel

from ..config import Settings
from ..domain import Place
from ..harness.errors import ToolNotFound
from ..harness.tools import ToolResult, ToolSpec
from .catalogue import PROVIDER_MOCK, find_city, slug
from .http import get_json


class PlacesIn(BaseModel):
    city: str
    lat: float
    lon: float
    limit: int = 15


def places_offline(args: PlacesIn) -> ToolResult:
    rec = find_city(args.city)
    places = [
        Place(id=f"{slug(rec['name'])}-{slug(p['name'])}", city=rec["name"], source="mock",
              provider=PROVIDER_MOCK, **p).model_dump(mode="json")
        for p in rec["places"]
    ][: args.limit]
    return ToolResult(data=places, source="mock", provider=PROVIDER_MOCK,
                      note="Sample places. Opening hours and prices are illustrative and must be confirmed.")


TAG_WORDS = {"museums": "culture", "historic": "history", "architecture": "architecture", "natural": "nature",
             "cultural": "culture", "view_points": "views", "foods": "food", "shops": "shopping"}


def make_places_live(settings: Settings):
    def live(args: PlacesIn) -> ToolResult:
        rows = get_json("https://api.opentripmap.com/0.1/en/places/radius", {
            "radius": 8000, "lon": args.lon, "lat": args.lat, "kinds": "interesting_places",
            "rate": 2, "format": "json", "limit": args.limit * 2, "apikey": settings.opentripmap_key})
        places = []
        for row in rows:
            if not row.get("name"):
                continue
            kinds = row.get("kinds", "")
            tags = sorted({tag for word, tag in TAG_WORDS.items() if word in kinds}) or ["culture"]
            places.append(Place(
                id=row.get("xid", slug(row["name"])), name=row["name"], city=args.city,
                category=kinds.split(",")[0] or "attraction", tags=tags, indoor="museums" in kinds,
                lat=row["point"]["lat"], lon=row["point"]["lon"], open="09:00", close="18:00",
                duration_min=90, cost_pp=0.0, rating=min(5.0, 3.0 + float(row.get("rate", 2)) * 0.3),
                source="live", provider="OpenTripMap").model_dump(mode="json"))
        if not places:
            raise ToolNotFound(f"no attractions found near {args.city}")
        return ToolResult(data=places[: args.limit], source="live", provider="OpenTripMap",
                          note="This provider has no opening hours or prices; defaults (09:00-18:00, free) are assumed.")
    return live


def places_spec(settings: Settings) -> ToolSpec:
    return ToolSpec("find_places", "Attractions and local places", PlacesIn, places_offline,
                    make_places_live(settings),
                    live_enabled=lambda: bool(settings.opentripmap_key) and not settings.force_mock)
