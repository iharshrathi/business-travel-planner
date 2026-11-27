"""Timeout + retry wrapper used for every tool call."""
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from .errors import ToolError

_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="tool")


def run_with_retry(fn, retries: int = 2, timeout_s: float = 10.0, backoff_s: float = 0.3):
    """Run fn(); retry transient failures. Returns (result, attempts).

    - A call slower than `timeout_s` counts as a failure and is retried.
    - ToolError with retryable=False (e.g. "city not found") is raised immediately.
    - After `retries` extra attempts the last error is raised as a ToolError.
    """
    attempts = 0
    while True:
        attempts += 1
        future = _pool.submit(fn)
        try:
            return future.result(timeout=timeout_s), attempts
        except FutureTimeout:
            error: Exception = ToolError(f"timed out after {timeout_s}s")
        except ToolError as exc:
            if not exc.retryable:
                raise
            error = exc
        if attempts > retries:
            if isinstance(error, ToolError):
                raise error
            raise ToolError(str(error)) from error
        time.sleep(backoff_s * attempts)
