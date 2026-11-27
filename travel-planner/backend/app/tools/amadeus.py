"""Tiny Amadeus Self-Service client (used by the live flight and hotel adapters)."""
import time

from ..config import Settings
from ..harness.errors import ToolError
from .http import get_json, post_form

_tokens: dict = {}  # client_id -> (token, expires_at)


def _token(settings: Settings) -> str:
    cached = _tokens.get(settings.amadeus_client_id)
    if cached and cached[1] > time.time() + 30:
        return cached[0]
    body = post_form(f"{settings.amadeus_base_url}/v1/security/oauth2/token", {
        "grant_type": "client_credentials",
        "client_id": settings.amadeus_client_id,
        "client_secret": settings.amadeus_client_secret})
    token = body.get("access_token")
    if not token:
        raise ToolError("Amadeus did not return an access token")
    _tokens[settings.amadeus_client_id] = (token, time.time() + int(body.get("expires_in", 1700)))
    return token


def amadeus_get(settings: Settings, path: str, params: dict) -> dict:
    return get_json(f"{settings.amadeus_base_url}{path}", params,
                    headers={"Authorization": f"Bearer {_token(settings)}"})


def city_code(settings: Settings, city: str, known_iata: str | None = None) -> str:
    """IATA code for a city: from our sample table if we have it, otherwise ask Amadeus."""
    if known_iata:
        return known_iata
    body = amadeus_get(settings, "/v1/reference-data/locations",
                       {"keyword": city, "subType": "CITY,AIRPORT", "page[limit]": 1})
    data = body.get("data") or []
    if not data:
        raise ToolError(f"Amadeus has no airport/city code for '{city}'")
    return data[0]["iataCode"]
