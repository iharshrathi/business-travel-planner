"""Error types used by the harness. Each one tells the caller what to do next."""


class ToolError(Exception):
    """A tool or provider failed. `retryable=True` means trying again may help."""

    retryable = True


class ToolNotFound(ToolError):
    """The provider answered, but the thing asked for does not exist (e.g. unknown city). Do not retry."""

    retryable = False


class PermissionDenied(Exception):
    """An agent tried to use a tool it is not allowed to use."""


class ApprovalRequired(Exception):
    """An external action was attempted without an approved request from the user."""


class InvalidInput(Exception):
    """The input to an agent or tool failed validation."""


class AgentFailure(Exception):
    """An agent could not finish even after retries."""
