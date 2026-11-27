"""Builds the tool registry: every tool the agents can use, in one readable list."""
from typing import Optional

from pydantic import BaseModel

from ..config import Settings
from ..harness.tools import ToolRegistry, ToolResult, ToolSpec
from ..rag.store import KnowledgeIndex
from .booking import booking_spec
from .flights import flights_spec
from .hotels import hotels_spec
from .maps import geocode_spec, travel_time_spec
from .places import places_spec
from .weather import weather_spec


class KnowledgeIn(BaseModel):
    query: str
    top_k: int = 3
    kind: Optional[str] = None  # "destination_guide" or "policy"
    destination: Optional[str] = None


def knowledge_spec(index: KnowledgeIndex) -> ToolSpec:
    def search(args: KnowledgeIn) -> ToolResult:
        hits = index.search(args.query, args.top_k, args.kind, args.destination)
        return ToolResult(data=[h.model_dump(mode="json") for h in hits], source="knowledge_base",
                          provider="Curated knowledge base (not live data)",
                          note="Retrieved from stored documents, not from a live service.")

    return ToolSpec("retrieve_knowledge", "Search destination guides and company policy", KnowledgeIn, search)


def build_registry(settings: Settings, knowledge: KnowledgeIndex | None = None) -> ToolRegistry:
    registry = ToolRegistry(settings.tool_timeout_s, settings.tool_retries)
    for spec in (
        geocode_spec(settings),
        weather_spec(settings),
        places_spec(settings),
        flights_spec(settings),
        hotels_spec(settings),
        travel_time_spec(settings),
        knowledge_spec(knowledge or KnowledgeIndex()),
        booking_spec(),
    ):
        registry.register(spec)
    return registry
