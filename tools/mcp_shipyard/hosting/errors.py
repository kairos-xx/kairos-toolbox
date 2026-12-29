# Copyright (c) 2026 Project contributors.
"""Typed errors the application MCP service reports to its callers.

Each error carries the HTTP status the REST surface answers with; the
MCP surface reports them as tool errors instead.
"""


class ServiceError(RuntimeError):
    """Base of every failure the service turns into a client problem.

    Attributes:
        status_code: HTTP status the REST surface answers with.

    """

    status_code: int = 500


class UnauthorizedError(ServiceError):
    """Raised when a request carries no valid API key.

    Attributes:
        status_code: HTTP status the REST surface answers with.

    """

    status_code: int = 401


class NotFoundError(ServiceError):
    """Raised when a run, report or hook does not exist.

    Attributes:
        status_code: HTTP status the REST surface answers with.

    """

    status_code: int = 404


class ForbiddenError(ServiceError):
    """Raised when a principal may not touch the requested object.

    Attributes:
        status_code: HTTP status the REST surface answers with.

    """

    status_code: int = 403


class InvalidRequestError(ServiceError):
    """Raised when a request fails validation.

    Attributes:
        status_code: HTTP status the REST surface answers with.

    """

    status_code: int = 400
