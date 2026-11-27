"""Weather tool. Live: Open-Meteo (free, no key). Offline: clearly labelled sample weather."""
from datetime import date, timedelta

from pydantic import BaseModel

from ..config import Settings
from ..domain import WeatherDay
from ..harness.errors import ToolNotFound
from ..harness.tools import ToolResult, ToolSpec
from .catalogue import PROVIDER_MOCK, _load, stable_number
from .http import get_json


class WeatherIn(BaseModel):
    city: str
    lat: float
    lon: float
    start: date
    end: date


def describe(rain: int) -> str:
    if rain >= 60:
        return "Rain likely"
    if rain >= 30:
        return "Chance of showers"
    return "Mostly dry"


def weather_offline(args: WeatherIn) -> ToolResult:
    climate = _load().get(args.city, {}).get("climate", {"temp": 15, "rain": 40})
    days, d = [], args.start
    while d <= args.end:
        wobble = stable_number(args.city, d.isoformat())
        rain = max(0, min(100, int(climate["rain"] + (wobble - 0.5) * 60)))
        high = round(climate["temp"] + 3 + (wobble - 0.5) * 6, 1)
        days.append(WeatherDay(date=d, temp_max_c=high, temp_min_c=round(high - 7, 1),
                               rain_probability=rain, summary=describe(rain)).model_dump(mode="json"))
        d += timedelta(days=1)
    return ToolResult(data=days, source="mock", provider=PROVIDER_MOCK,
                      note="Sample weather for planning only. This is NOT a real forecast.")


def make_weather_live(settings: Settings):
    def live(args: WeatherIn) -> ToolResult:
        if args.end > date.today() + timedelta(days=15):
            raise ToolNotFound("trip is beyond the 16-day forecast window")
        body = get_json("https://api.open-meteo.com/v1/forecast", {
            "latitude": args.lat, "longitude": args.lon, "timezone": "auto",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "start_date": args.start.isoformat(), "end_date": args.end.isoformat()})
        daily = body["daily"]
        days = []
        for i, day in enumerate(daily["time"]):
            rain = int(daily["precipitation_probability_max"][i] or 0)
            days.append(WeatherDay(date=day, temp_max_c=daily["temperature_2m_max"][i],
                                   temp_min_c=daily["temperature_2m_min"][i], rain_probability=rain,
                                   summary=describe(rain)).model_dump(mode="json"))
        return ToolResult(data=days, source="live", provider="Open-Meteo")
    return live


def weather_spec(settings: Settings) -> ToolSpec:
    return ToolSpec("get_weather", "Daily weather for a destination", WeatherIn, weather_offline,
                    make_weather_live(settings),
                    live_enabled=lambda: settings.weather_live and not settings.force_mock)
