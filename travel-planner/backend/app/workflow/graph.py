"""The central orchestrator: a LangGraph state machine that runs the agents in order.

    START -> (chat message?) -> assistant -> research -> comparison -> budget -> itinerary -> validation -> END
                                    |                                              ^             |
                                    | (no replan needed)                           +-- retry ----+
                                    +--> END                              (only if activities exceed their budget)

Entering the graph at different points is how replanning stays small:
  new trip            -> starts at research
  budget change       -> starts at budget          (flights/hotels are NOT searched again)
  travellers change   -> starts at comparison
  replace attraction  -> starts at itinerary       (only the affected day is rebuilt)
  question            -> assistant only
"""
from operator import add
from typing import Annotated, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from ..agents import assistant, budget, comparison, itinerary, research, validation
from ..domain import (AssistantOutput, BudgetPlan, ComparisonOutput, ItineraryPlan, ResearchOutput, ValidationReport)
from ..harness.runner import AgentSpec, run_agent

MAX_ITINERARY_RETRIES = 2


class PlanState(TypedDict, total=False):
    trip_id: int
    requirements: dict
    message: str  # present only for chat-driven runs
    history: list  # recent chat messages (conversation memory)
    start_from: Optional[str]  # research | compare | budget | itinerary
    edits: dict
    cap_reduction: float
    attempts: int
    failed: bool
    assistant: dict
    research: dict
    options: dict
    budget: dict
    itinerary: dict
    validation: dict
    errors: Annotated[list, add]
    agents_run: Annotated[list, add]


AGENTS = {
    "assistant_agent": AgentSpec("assistant", "assistant", assistant.run, AssistantOutput,
                                 requires=("requirements", "message")),
    "research_agent": AgentSpec("research", "research", research.run, ResearchOutput, requires=("requirements",)),
    "comparison_agent": AgentSpec("comparison", "options", comparison.run, ComparisonOutput,
                                  requires=("requirements", "research")),
    "budget_agent": AgentSpec("budget", "budget", budget.run, BudgetPlan, requires=("requirements", "options")),
    "itinerary_agent": AgentSpec("itinerary", "itinerary", itinerary.run, ItineraryPlan,
                                 requires=("requirements", "research", "options", "budget")),
    # Validation is not critical: if it crashes the plan is still shown, flagged as "not validated".
    "validation_agent": AgentSpec("validation", "validation", validation.run, ValidationReport,
                                  requires=("requirements", "research", "options", "budget", "itinerary"),
                                  critical=False),
}
ENTRY_NODE = {"research": "research_agent", "compare": "comparison_agent", "budget": "budget_agent",
              "itinerary": "itinerary_agent"}


def _node(name: str):
    spec = AGENTS[name]

    def run(state: PlanState, config) -> dict:
        context = config["configurable"]["run"]
        update = run_agent(spec, dict(state), context, context.settings.agent_retries)
        if name == "assistant_agent" and "assistant" in update:  # hand the updated trip context to the next agents
            out = update["assistant"]
            update.update(requirements=out["requirements"], start_from=out["start_from"], edits=out["edits"])
        return update

    return run


def _retry_itinerary(state: PlanState) -> dict:
    """Lower the activity budget by the amount we overspent, then plan the itinerary again."""
    expenses, cap = state["validation"]["expenses"], state["budget"]["activity_cap"]
    over = expenses["activities"] - (cap - state.get("cap_reduction", 0.0))
    return {"cap_reduction": state.get("cap_reduction", 0.0) + max(over, 0) + 0.01,
            "attempts": state.get("attempts", 0) + 1}


def _entry(state: PlanState) -> str:
    if state.get("message"):
        return "assistant_agent"
    return ENTRY_NODE[state.get("start_from") or "research"]


def _after_assistant(state: PlanState) -> str:
    if state.get("failed") or not state.get("start_from"):
        return END
    return ENTRY_NODE[state["start_from"]]


def _continue_to(next_node: str):
    return lambda state: END if state.get("failed") else next_node


def _after_validation(state: PlanState) -> str:
    report = state.get("validation")
    fixable = report and any(i["code"] == "ACTIVITY_OVER_CAP" for i in report["issues"])
    if not state.get("failed") and fixable and state.get("attempts", 0) < MAX_ITINERARY_RETRIES:
        return "retry_itinerary"
    return END


def build_graph():
    g = StateGraph(PlanState)
    for name in AGENTS:
        g.add_node(name, _node(name))
    g.add_node("retry_itinerary", _retry_itinerary)

    g.add_conditional_edges(START, _entry, [*AGENTS.keys()])
    g.add_conditional_edges("assistant_agent", _after_assistant, [*ENTRY_NODE.values(), END])
    g.add_conditional_edges("research_agent", _continue_to("comparison_agent"), ["comparison_agent", END])
    g.add_conditional_edges("comparison_agent", _continue_to("budget_agent"), ["budget_agent", END])
    g.add_conditional_edges("budget_agent", _continue_to("itinerary_agent"), ["itinerary_agent", END])
    g.add_conditional_edges("itinerary_agent", _continue_to("validation_agent"), ["validation_agent", END])
    g.add_conditional_edges("validation_agent", _after_validation, ["retry_itinerary", END])
    g.add_edge("retry_itinerary", "itinerary_agent")
    return g.compile()


GRAPH = build_graph()


def run_workflow(initial_state: dict, run_context) -> dict:
    """Run the graph. `run_context` carries the tools, LLM, tracer and settings."""
    return GRAPH.invoke(initial_state, config={"configurable": {"run": run_context}})
