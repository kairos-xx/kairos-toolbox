"""Bind approved disposable-environment pipelines to authenticated surfaces."""

from json import JSONDecodeError, loads
from typing import Final, cast, final

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from mcp_shipyard.broker import EnvironmentBroker
from mcp_shipyard.environments import EnvironmentPolicyError
from mcp_shipyard.hosting.errors import (
    ForbiddenError,
    InvalidRequestError,
    UnauthorizedError,
)
from mcp_shipyard.models import JsonObject, JsonValue
from mcp_shipyard.pipelines import PipelineRequest, PipelineTool
from mcp_shipyard.tools import ToolRegistry, ToolSpec
from tools.conjure.job_security import Principal


@final
class Constants:
    """Bound managed-operation request data.

    Attributes:
        request_bytes: Maximum JSON request body.

    """

    request_bytes: Final[int] = 1024 * 1024


class ManagedEnvironments:
    """Share one generic broker between authenticated MCP and REST."""

    def __init__(self, *, broker: EnvironmentBroker) -> None:
        """Bind explicit operator configuration without selecting a backend.

        Args:
            broker: Approved profiles, providers and durable leases.

        """
        self._broker: EnvironmentBroker = broker
        self._specifications: dict[str, ToolSpec] = {
            spec.name.removeprefix("environment_"): spec
            for spec in broker.specifications()
        }

    @property
    def scopes(self) -> frozenset[str]:
        """Expose only the explicit permissions understood by this adapter.

        Returns:
            Granular managed-environment permission names.

        """
        return frozenset(spec.scope for spec in self._specifications.values())

    def register(self, *, registry: ToolRegistry[Principal]) -> None:
        """Add reusable worker tools alongside the application's own tools.

        Args:
            registry: Authenticated application's tool registry.

        """
        for operation, spec in self._specifications.items():
            registry.register(
                spec=ToolSpec(
                    name=f"worker_{operation}",
                    description=spec.description,
                    scope=spec.scope,
                    properties=spec.properties,
                    required=spec.required,
                ),
                handler=PipelineTool(pipeline=operation, executor=self),
            )

    def execute(self, *, request: PipelineRequest[Principal]) -> JsonObject:
        """Derive fixed-operation ownership from trusted authentication.

        Args:
            request: Operation and immutable transport-authenticated subject.

        Returns:
            Actual broker result, independent of the provider or application.

        Raises:
            InvalidRequestError: When operation or policy data is invalid.
            ForbiddenError: When the subject lacks the operation's scope.

        """
        spec: ToolSpec | None = self._specifications.get(request.pipeline)
        if spec is None:
            msg: str = "Unknown managed environment operation"
            raise InvalidRequestError(msg)
        if not request.principal.permits(scope=spec.scope):
            msg = "Managed environment permission is required"
            raise ForbiddenError(msg)
        try:
            return self._broker.execute(
                request=PipelineRequest(
                    pipeline=request.pipeline,
                    principal=request.principal.name,
                    payload=request.payload,
                ),
            )
        except EnvironmentPolicyError as error:
            raise InvalidRequestError(str(object=error)) from error

    async def http(self, request: Request, operation: str) -> JsonObject:
        """Serve bounded POST operations using middleware-established identity.

        Args:
            request: Authenticated request; payload cannot choose its owner.
            operation: Fixed catalog operation selected by the route.

        Returns:
            The same result exposed by the corresponding MCP worker tool.

        Raises:
            InvalidRequestError: When JSON is malformed or oversized.

        """
        principal: Principal = _principal(request=request)
        body: bytearray = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > Constants.request_bytes:
                msg: str = "Managed request exceeded its byte limit"
                raise InvalidRequestError(msg)
            body.extend(chunk)
        try:
            payload: JsonValue = cast(typ="JsonValue", val=loads(s=body))
        except JSONDecodeError as error:
            msg = "Managed request must contain a JSON object"
            raise InvalidRequestError(msg) from error
        if not isinstance(payload, dict):
            msg = "Managed request must contain a JSON object"
            raise InvalidRequestError(msg)
        return await run_in_threadpool(
            func=self.execute,
            request=PipelineRequest(
                pipeline=operation,
                principal=principal,
                payload=payload,
            ),
        )

    async def profiles(self, request: Request) -> JsonObject:
        """List approved profiles without accepting query-string operations.

        Args:
            request: Middleware-authenticated request.

        Returns:
            Operator-approved environment catalog.

        """
        return self.execute(
            request=PipelineRequest(
                pipeline="profiles",
                principal=_principal(request=request),
                payload={},
            ),
        )

    def reap(self) -> tuple[str, ...]:
        """Reap expired workers from the runtime's owned maintenance loop.

        Returns:
            Confirmed destroyed worker identifiers.

        """
        return self._broker.reap()

    def close(self) -> None:
        """Destroy owned workers before the runtime closes its stores."""
        self._broker.close()


def _principal(*, request: Request) -> Principal:
    """Require identity supplied by trusted authentication middleware.

    Args:
        request: Current HTTP request.

    Returns:
        Authenticated principal, independent of request parameters.

    Raises:
        UnauthorizedError: When middleware did not authenticate the request.

    """
    candidate: Principal | None = getattr(request.state, "principal", None)
    if not isinstance(candidate, Principal):
        msg: str = "Authentication required"
        raise UnauthorizedError(msg)
    return candidate
