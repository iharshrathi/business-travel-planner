"""Which agent may use which tool. Anything not listed here is refused.

Note: no agent can call `execute_booking`. Only the approvals API can, and only
after the user has approved a specific request.
"""

AGENT_TOOLS = {
    "assistant": {"retrieve_knowledge"},
    "research": {"geocode", "get_weather", "find_places", "retrieve_knowledge"},
    "comparison": {"search_flights", "search_hotels", "travel_time"},
    "budget": set(),  # pure calculation on data it was given
    "itinerary": {"travel_time"},
    "validation": {"retrieve_knowledge"},
    # Not an agent: the approvals API acts on behalf of the signed-in user.
    "approval_service": {"execute_booking"},
}
