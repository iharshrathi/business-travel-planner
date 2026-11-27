"""Loads the SAMPLE city data used by the mock adapters, plus small geometry helpers."""
import json
import math
import re
import zlib
from functools import lru_cache
from pathlib import Path

from ..harness.errors import ToolNotFound
from ..planning_utils import normalise_city

PROVIDER_MOCK = "Sample data (mock adapter) - not live availability"


@lru_cache(maxsize=1)
def _load() -> dict:
    data = json.loads((Path(__file__).parent / "mock_data" / "cities.json").read_text(encoding="utf-8"))
    data.pop("_comment", None)
    return data


def supported_cities() -> list[str]:
    return sorted(_load())


def find_city(name: str) -> dict:
    """Return the sample record for a city (raises ToolNotFound if we have none)."""
    city = normalise_city(name)
    record = _load().get(city)
    if record is None:
        raise ToolNotFound(
            f"No sample data for '{name}'. Sample cities: {', '.join(supported_cities())}. "
            "Add API keys in .env to search other cities."
        )
    return {"name": city, **record}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def stable_number(*parts) -> float:
    """Deterministic pseudo-random number in [0, 1) so sample data is repeatable."""
    return (zlib.crc32("|".join(str(p) for p in parts).encode()) % 10_000) / 10_000


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
