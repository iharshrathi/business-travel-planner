"""Live provider adapters, tested against stubbed HTTP responses (no network, no real credentials).

These check that we parse each provider's response format correctly and handle its errors.
They do not prove the providers accept our credentials - that needs a real key (see README).
"""
import httpx
import pytest

from app.harness.errors import ToolError, ToolNotFound
from app.tools import amadeus, flights, hotels, http, maps, places, weather
from tests.conftest import future


class FakeResponse:
    def __init__(self, status=200, body=None):
        self.status_code, self._body, self.text = status, body if body is not None else {}, str(body)

    def json(self):
        return self._body


@pytest.fixture()
def live_settings(settings):
    settings.force_mock = False
    settings.amadeus_client_id, settings.amadeus_client_secret = "id", "secret"
    settings.opentripmap_key, settings.ors_key = "otm", "ors"
    amadeus._tokens.clear()
    return settings


def stub(monkeypatch, routes: dict):
    """Route URL fragments to canned responses; records every request."""
    seen = []

    def fake(url, **kwargs):
        seen.append((url, kwargs))
        for fragment, response in routes.items():
            if fragment in url:
                return response if isinstance(response, FakeResponse) else FakeResponse(200, response)
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(http.httpx, "get", fake)
    monkeypatch.setattr(http.httpx, "post", fake)
    return seen


def test_geocode_live(monkeypatch, live_settings):
    stub(monkeypatch, {"geocoding-api": {"results": [{"name": "Paris", "latitude": 48.85, "longitude": 2.35, "country": "France"}]}})
    result = maps.geocode_live(maps.GeocodeIn(city="Paris"))
    assert result.source == "live" and result.data["country"] == "France"


def test_geocode_live_not_found(monkeypatch):
    stub(monkeypatch, {"geocoding-api": {}})
    with pytest.raises(ToolNotFound):
        maps.geocode_live(maps.GeocodeIn(city="Nowhere"))


def test_weather_live_parses_days(monkeypatch, live_settings):
    start = future(2)
    body = {"daily": {"time": [start.isoformat()], "temperature_2m_max": [14.2], "temperature_2m_min": [7.1],
                      "precipitation_probability_max": [70]}}
    stub(monkeypatch, {"open-meteo": body})
    result = weather.make_weather_live(live_settings)(weather.WeatherIn(city="Paris", lat=1, lon=2, start=start, end=start))
    assert result.source == "live" and result.data[0]["summary"] == "Rain likely"


def test_weather_beyond_forecast_window_falls_back_to_labelled_sample(live_settings, services):
    live_settings.force_mock = False
    services.tools.register(weather.weather_spec(live_settings))
    result = services.tools.call("research", "get_weather", {"city": "Paris", "lat": 1, "lon": 2,
                                                             "start": future(60), "end": future(62)})
    assert result.source == "mock" and "Live provider unavailable" in result.note


def test_places_live_maps_opentripmap(monkeypatch, live_settings):
    rows = [{"name": "Old Fort", "xid": "X1", "point": {"lon": 1.0, "lat": 2.0}, "kinds": "historic,architecture", "rate": 3},
            {"name": "", "xid": "X2", "point": {"lon": 1, "lat": 2}, "kinds": "x"}]
    stub(monkeypatch, {"opentripmap": rows})
    result = places.make_places_live(live_settings)(places.PlacesIn(city="Pune", lat=1, lon=2))
    assert result.source == "live" and len(result.data) == 1
    assert result.data[0]["tags"] == ["architecture", "history"] and "no opening hours" in result.note


def test_flights_live_parses_amadeus_offers(monkeypatch, live_settings):
    offer = {"id": "1", "price": {"grandTotal": "840.50"},
             "itineraries": [{"duration": "PT9H35M", "segments": [
                 {"carrierCode": "XX", "departure": {"at": "2030-01-10T14:15:00"}, "arrival": {"at": "2030-01-10T16:00:00"}},
                 {"carrierCode": "XX", "departure": {"at": "2030-01-10T17:00:00"}, "arrival": {"at": "2030-01-10T19:50:00"}}]}]}
    seen = stub(monkeypatch, {"oauth2/token": {"access_token": "tok", "expires_in": 1799},
                              "flight-offers": {"data": [offer], "dictionaries": {"carriers": {"XX": "Example Air"}}}})
    result = flights.make_flights_live(live_settings)(
        flights.FlightsIn(origin="Mumbai", destination="London", depart_date=future(10), travellers=2))
    option = result.data[0]
    assert result.source == "live" and option["airline"] == "Example Air" and option["stops"] == 1
    assert option["duration_min"] == 575 and option["total_price"] == 840.5 and option["price_per_person"] == 420.25
    assert any(kw.get("headers", {}).get("Authorization") == "Bearer tok" for _, kw in seen)  # token was sent


def test_amadeus_token_is_cached(monkeypatch, live_settings):
    seen = stub(monkeypatch, {"oauth2/token": {"access_token": "tok", "expires_in": 1799}, "locations": {"data": []}})
    amadeus.amadeus_get(live_settings, "/v1/reference-data/locations", {})
    amadeus.amadeus_get(live_settings, "/v1/reference-data/locations", {})
    assert sum("oauth2/token" in url for url, _ in seen) == 1


def test_hotels_live_parses_amadeus_offers(monkeypatch, live_settings):
    stub(monkeypatch, {"oauth2/token": {"access_token": "tok", "expires_in": 1799},
                       "hotels/by-city": {"data": [{"hotelId": "H1"}]},
                       "hotel-offers": {"data": [{"hotel": {"hotelId": "H1", "name": "EXAMPLE HOTEL", "latitude": 51.51, "longitude": -0.12},
                                                  "offers": [{"price": {"total": "900.00"}}]}]}})
    result = hotels.make_hotels_live(live_settings)(
        hotels.HotelsIn(city="London", check_in=future(10), check_out=future(13), travellers=2))
    h = result.data[0]
    assert result.source == "live" and h["name"] == "Example Hotel"
    assert h["price_per_night"] == 150.0 and h["total_price"] == 900.0 and h["stars"] == 0  # stars unknown, not invented


@pytest.mark.parametrize("status, retryable", [(500, True), (503, True), (429, True), (400, False), (401, False)])
def test_http_errors_are_classified(monkeypatch, status, retryable):
    stub(monkeypatch, {"x.test": FakeResponse(status, {"error": "e"})})
    with pytest.raises(ToolError) as err:
        http.get_json("https://x.test/api")
    assert err.value.retryable is retryable


def test_404_is_not_found_and_network_errors_are_retryable(monkeypatch):
    stub(monkeypatch, {"x.test": FakeResponse(404, {})})
    with pytest.raises(ToolNotFound):
        http.get_json("https://x.test/api")

    def boom(url, **kwargs):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(http.httpx, "get", boom)
    with pytest.raises(ToolError) as err:
        http.get_json("https://x.test/api")
    assert err.value.retryable


def test_registry_uses_live_adapter_when_enabled_and_retries_5xx(monkeypatch, live_settings, services):
    calls = []

    def fake(url, **kwargs):
        calls.append(url)
        if len(calls) == 1:
            return FakeResponse(503, {})
        return FakeResponse(200, {"results": [{"name": "Paris", "latitude": 48.85, "longitude": 2.35, "country": "France"}]})

    monkeypatch.setattr(http.httpx, "get", fake)
    services.tools.register(maps.geocode_spec(live_settings))
    span_calls = []
    result = services.tools.call("research", "geocode", {"city": "Paris"}, span=type("S", (), {"add_tool_call": lambda self, **kw: span_calls.append(kw)})())
    assert result.source == "live" and len(calls) == 2 and span_calls[0]["attempts"] == 2
