"""One place for outgoing HTTP so every provider error becomes a ToolError the harness understands."""
import httpx

from ..harness.errors import ToolError, ToolNotFound


def _check(response: httpx.Response) -> dict:
    if response.status_code == 429 or response.status_code >= 500:
        raise ToolError(f"provider error {response.status_code}")  # retryable
    if response.status_code >= 400:
        error = ToolNotFound if response.status_code == 404 else ToolError
        exc = error(f"provider rejected request ({response.status_code}): {response.text[:120]}")
        exc.retryable = False
        raise exc
    try:
        return response.json()
    except ValueError as exc:
        raise ToolError("provider returned invalid JSON") from exc


def get_json(url: str, params: dict | None = None, headers: dict | None = None, timeout: float = 8.0) -> dict:
    try:
        return _check(httpx.get(url, params=params, headers=headers, timeout=timeout))
    except httpx.HTTPError as exc:
        raise ToolError(f"network error: {exc}") from exc


def post_form(url: str, data: dict, timeout: float = 8.0) -> dict:
    try:
        return _check(httpx.post(url, data=data, timeout=timeout))
    except httpx.HTTPError as exc:
        raise ToolError(f"network error: {exc}") from exc
