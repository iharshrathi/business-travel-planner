"""Travel Research Agent: gathers facts about each destination.

Tools used: geocode, get_weather, find_places (live or labelled sample), retrieve_knowledge (RAG).
Live API data and knowledge-base text stay in separate fields so they are never mixed up.
"""
from ..domain import DestinationBrief, GeoPoint, KnowledgeSnippet, Place, ResearchOutput, TripRequirements, WeatherDay
from ..harness.context import AgentContext
from ..planning_utils import stays


def _fallback_summary(brief: DestinationBrief) -> str:
    parts = [f"{brief.city}, {brief.country}." if brief.country else f"{brief.city}."]
    if brief.weather:
        low = min(w.temp_min_c for w in brief.weather)
        high = max(w.temp_max_c for w in brief.weather)
        wet = sum(1 for w in brief.weather if w.rain_probability >= 60)
        label = "forecast" if brief.weather_source == "live" else "sample weather (not a forecast)"
        parts.append(f"{label}: {low:.0f} to {high:.0f} C, rain likely on {wet} of {len(brief.weather)} days.")
    if brief.places:
        top = sorted(brief.places, key=lambda p: -p.rating)[:3]
        parts.append("Top-rated places: " + ", ".join(p.name for p in top) + ".")
    if brief.knowledge:
        parts.append("Local tip: " + brief.knowledge[0].text.split(": ", 1)[-1][:160])
    return " ".join(parts)


def run(state: dict, ctx: AgentContext) -> ResearchOutput:
    req = TripRequirements(**state["requirements"])
    origin = GeoPoint(**ctx.call("geocode", {"city": req.origin}).data)
    stay_by_city = {s.city: s for s in stays(req)}

    briefs = []
    for city in req.destinations:
        geo = GeoPoint(**ctx.call("geocode", {"city": city}).data)
        stay = stay_by_city[city]
        weather = ctx.call("get_weather", {"city": city, "lat": geo.lat, "lon": geo.lon,
                                           "start": stay.check_in, "end": stay.check_out})
        places = ctx.call("find_places", {"city": city, "lat": geo.lat, "lon": geo.lon, "limit": 20})
        guide = ctx.call("retrieve_knowledge", {
            "query": f"{city} getting around tipping business etiquette safety",
            "top_k": 3, "kind": "destination_guide", "destination": city})
        brief = DestinationBrief(
            city=city, country=geo.country, lat=geo.lat, lon=geo.lon, geo_source=geo.source,
            weather=[WeatherDay(**w) for w in weather.data], weather_source=weather.source,
            weather_provider=weather.provider, weather_note=weather.note,
            places=[Place(**p) for p in places.data], places_source=places.source,
            knowledge=[KnowledgeSnippet(**k) for k in guide.data])
        brief.summary = ctx.write_text(
            f"Write a 2-sentence briefing for a business traveller going to {city}. Facts: "
            f"{brief.model_dump_json(include={'weather', 'knowledge'})}", _fallback_summary(brief))
        briefs.append(brief)

    policy = ctx.call("retrieve_knowledge", {
        "query": "hotel flight allowance approval manager sign-off", "top_k": 3, "kind": "policy"})
    return ResearchOutput(origin=origin, destinations=briefs,
                          policy=[KnowledgeSnippet(**k) for k in policy.data])
