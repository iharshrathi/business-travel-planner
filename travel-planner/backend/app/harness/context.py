"""The objects an agent is given: shared run context + a per-agent helper."""
from dataclasses import dataclass

from ..config import Settings
from ..llm import LLMClient, LLMError
from .tools import ToolRegistry, ToolResult
from .tracing import AgentSpan, Tracer


@dataclass
class RunContext:
    """Everything one workflow run shares. Passed to the graph through its config."""

    settings: Settings
    tools: ToolRegistry
    llm: LLMClient
    tracer: Tracer


class AgentContext:
    """What a single agent sees: its allowed tools, the LLM (with fallback), and its trace span."""

    def __init__(self, agent: str, run: RunContext, span: AgentSpan):
        self.agent = agent
        self.run = run
        self.span = span

    def call(self, tool: str, payload: dict, approval_id: int | None = None) -> ToolResult:
        return self.run.tools.call(self.agent, tool, payload, span=self.span, approval_id=approval_id)

    def write_text(self, prompt: str, fallback: str) -> str:
        """LLM-written text, or the rule-based `fallback` if the LLM is off or fails."""
        if not self.run.llm.enabled:
            self.span.llm_events.append("fallback:no_llm")
            return fallback
        try:
            text = self.run.llm.text(prompt)
            self.span.llm_events.append("llm:ok")
            return text
        except LLMError as exc:
            self.span.llm_events.append(f"fallback:{exc}")
            return fallback
