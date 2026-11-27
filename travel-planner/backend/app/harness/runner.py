"""Runs one agent safely: input check -> run -> validate output -> retry -> record.

An agent is just a function `run(state, ctx) -> pydantic model`. This wrapper gives
every agent the same reliability behaviour so the agents themselves stay simple.
"""
from dataclasses import dataclass
from typing import Callable

from pydantic import BaseModel, ValidationError

from .context import AgentContext, RunContext
from .errors import ApprovalRequired, InvalidInput, PermissionDenied, ToolNotFound


@dataclass
class AgentSpec:
    name: str
    state_key: str  # where the validated output is stored in the workflow state
    run: Callable[[dict, AgentContext], BaseModel]
    output_model: type[BaseModel]
    requires: tuple = ()  # state keys that must exist before this agent can run
    critical: bool = True  # if True, a failure stops the workflow


NO_RETRY = (PermissionDenied, ApprovalRequired, InvalidInput, ToolNotFound)


def _summarise(data: dict) -> dict:
    """Short, JSON-safe summary for the trace (sizes for collections, values for scalars)."""
    out = {}
    for key, value in data.items():
        if isinstance(value, (list, dict)):
            out[key] = f"{len(value)} items"
        elif isinstance(value, (str, int, float, bool)) or value is None:
            out[key] = value if not isinstance(value, str) else value[:80]
    return out


def run_agent(spec: AgentSpec, state: dict, run: RunContext, retries: int) -> dict:
    """Returns a partial state update for LangGraph."""
    span = run.tracer.start(spec.name, {"needs": list(spec.requires), "start_from": state.get("start_from")})
    ctx = AgentContext(spec.name, run, span)

    missing = [k for k in spec.requires if not state.get(k)]
    if missing:
        message = f"missing input: {', '.join(missing)}"
        span.finish("failed", error=message)
        return _failed(spec, message)

    last_error = ""
    for attempt in range(1, retries + 2):
        span.attempts = attempt
        try:
            raw = spec.run(state, ctx)
            payload = raw.model_dump(mode="json") if isinstance(raw, BaseModel) else raw
            output = spec.output_model.model_validate(payload)  # output validation
            data = output.model_dump(mode="json")
            span.output_valid = True
            span.finish("ok", _summarise(data))
            return {spec.state_key: data, "agents_run": [spec.name]}
        except ValidationError as exc:
            span.output_valid = False
            last_error = f"invalid output: {exc.errors()[0]['loc']} {exc.errors()[0]['msg']}"
        except NO_RETRY as exc:
            last_error = f"{type(exc).__name__}: {exc}"
            break
        except Exception as exc:  # error recovery: record it, retry once, then fail cleanly
            last_error = f"{type(exc).__name__}: {exc}"
    span.finish("failed", error=last_error)
    return _failed(spec, last_error)


def _failed(spec: AgentSpec, message: str) -> dict:
    update = {"errors": [{"agent": spec.name, "error": message}], "agents_run": [spec.name]}
    if spec.critical:
        update["failed"] = True
    return update
