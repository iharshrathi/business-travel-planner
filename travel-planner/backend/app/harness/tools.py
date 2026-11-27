"""Tool registry: permission checks, input validation, timeout/retry, live -> mock fallback, tracing."""
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Optional

from pydantic import BaseModel, ValidationError

from ..domain import Source
from .errors import ApprovalRequired, InvalidInput, PermissionDenied, ToolError
from .permissions import AGENT_TOOLS
from .retry import run_with_retry


class ToolResult(BaseModel):
    """What every tool returns. `source` tells the UI whether this is live, sample or computed data."""

    data: Any
    source: Source
    provider: str
    note: str = ""
    fetched_at: str = ""

    def model_post_init(self, __context) -> None:
        if not self.fetched_at:
            self.fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    # `offline` always works (sample data or pure calculation). `live` calls a real provider.
    offline: Callable[[Any], ToolResult]
    live: Optional[Callable[[Any], ToolResult]] = None
    live_enabled: Callable[[], bool] = lambda: False
    requires_approval: bool = False


class ToolRegistry:
    def __init__(self, tool_timeout_s: float = 10.0, tool_retries: int = 2, backoff_s: float = 0.3):
        self.specs: dict[str, ToolSpec] = {}
        self.timeout_s = tool_timeout_s
        self.retries = tool_retries
        self.backoff_s = backoff_s

    def register(self, spec: ToolSpec) -> None:
        self.specs[spec.name] = spec

    def call(self, agent: str, name: str, payload: dict, span=None, approval_id: Optional[int] = None) -> ToolResult:
        record = {"tool": name, "ok": False, "attempts": 0, "fallback_used": False, "source": None, "error": ""}
        t0 = datetime.now()
        try:
            result = self._call(agent, name, payload, approval_id, record)
            record.update(ok=True, source=result.source, provider=result.provider)
            return result
        except Exception as exc:
            record["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            record["duration_ms"] = round((datetime.now() - t0).total_seconds() * 1000, 1)
            if span is not None:
                span.add_tool_call(**record)

    def _call(self, agent: str, name: str, payload: dict, approval_id, record: dict) -> ToolResult:
        spec = self.specs.get(name)
        if spec is None:
            raise InvalidInput(f"unknown tool '{name}'")
        if name not in AGENT_TOOLS.get(agent, set()):
            raise PermissionDenied(f"agent '{agent}' may not use tool '{name}'")
        if spec.requires_approval and not approval_id:
            raise ApprovalRequired(f"tool '{name}' needs an approved request from the user")
        try:
            args = spec.input_model(**payload)
        except ValidationError as exc:
            raise InvalidInput(f"bad input for {name}: {exc.errors()[0]['msg']}") from exc

        if spec.live and spec.live_enabled():
            try:
                result, record["attempts"] = run_with_retry(
                    lambda: spec.live(args), self.retries, self.timeout_s, self.backoff_s)
                return result
            except ToolError as exc:
                # Live provider failed: fall back to the sample adapter, and say so clearly.
                record["fallback_used"] = True
                record["attempts"] = self.retries + 1
                result = spec.offline(args)
                result.note = f"Live provider unavailable ({exc}). Showing sample data instead. {result.note}".strip()
                return result
        record["attempts"] = 1
        return spec.offline(args)
