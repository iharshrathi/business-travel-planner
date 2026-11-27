"""Execution tracing: one span per agent run, with every tool call, retry and error."""
import time
import uuid

from sqlalchemy.orm import Session

from ..models import AgentRun


class AgentSpan:
    def __init__(self, agent: str, input_summary: dict):
        self.agent = agent
        self.input_summary = input_summary
        self.output_summary: dict = {}
        self.tool_calls: list[dict] = []
        self.llm_events: list[str] = []
        self.attempts = 1
        self.status = "running"
        self.error = ""
        self.output_valid = True
        self.duration_ms = 0.0
        self._t0 = time.perf_counter()

    def add_tool_call(self, **call) -> None:
        self.tool_calls.append(call)

    def finish(self, status: str, output_summary: dict | None = None, error: str = "") -> None:
        self.status = status
        self.output_summary = output_summary or {}
        self.error = error
        self.duration_ms = round((time.perf_counter() - self._t0) * 1000, 1)

    def to_dict(self) -> dict:
        return {
            "agent": self.agent, "status": self.status, "attempts": self.attempts,
            "duration_ms": self.duration_ms, "output_valid": self.output_valid,
            "tool_calls": self.tool_calls, "llm": self.llm_events, "error": self.error,
            "input_summary": self.input_summary, "output_summary": self.output_summary,
        }


class Tracer:
    """Collects spans for one workflow run, then saves them to the agent_runs table."""

    def __init__(self, trip_id: int):
        self.trip_id = trip_id
        self.workflow_id = uuid.uuid4().hex[:12]
        self.spans: list[AgentSpan] = []

    def start(self, agent: str, input_summary: dict | None = None) -> AgentSpan:
        span = AgentSpan(agent, input_summary or {})
        self.spans.append(span)
        return span

    def agents_ok(self) -> list[str]:
        return [s.agent for s in self.spans if s.status == "ok"]

    def save(self, db: Session) -> None:
        for s in self.spans:
            db.add(AgentRun(
                trip_id=self.trip_id, workflow_id=self.workflow_id, agent=s.agent, status=s.status,
                duration_ms=s.duration_ms, attempts=s.attempts, output_valid=s.output_valid,
                input_summary=s.input_summary,
                output_summary={**s.output_summary, "llm": s.llm_events} if s.llm_events else s.output_summary,
                tool_calls=s.tool_calls, error=s.error,
            ))
        db.commit()
