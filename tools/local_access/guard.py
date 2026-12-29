# Copyright (c) 2026 Project contributors.
"""FastAPI integration: inject and enforce the LAN classification."""

from __future__ import annotations

from contextvars import ContextVar
from functools import wraps
from inspect import Parameter, Signature, iscoroutinefunction, signature
from logging import Logger, getLogger
from typing import (
    TYPE_CHECKING,
    Annotated,
    Concatenate,
    Final,
    Protocol,
    cast,
    final,
    overload,
)

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request

from local_access.errors import LocalAccessError
from local_access.policy import LanDecision, LanPolicy, classify
from local_access.transport import ExtensionData, TransportConstants

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from starlette.types import Scope
type Endpoint = Callable[..., object]


class KeywordFlagEndpoint[R](Protocol):
    """Callable accepting the injected access flag as a keyword-only input."""

    def __call__(self, *, local_accessed: bool) -> R:
        """Accept the access classification as a required keyword.

        Args:
            local_accessed: Verified classification.

        Returns:
            The endpoint result.

        """
        ...


class LocalDecorator(Protocol):
    """Runtime structural contract for an injected endpoint decorator."""

    @overload
    def __call__[R](
        self,
        endpoint: KeywordFlagEndpoint[R],
        /,
    ) -> Callable[[], R]: ...
    @overload
    def __call__[**P, R](
        self,
        endpoint: Callable[Concatenate[bool, P], R],
        /,
    ) -> Callable[P, R]: ...
    def __call__(self, endpoint: Endpoint, /) -> Endpoint:
        """Decorate an endpoint while hiding its injected input.

        Args:
            endpoint: Function accepting the access classification.

        Returns:
            Endpoint with an ASGI-injected flag.

        """
        ...


@final
class GuardConstants:
    """Group the fixed values of the guard.

    Attributes:
        flag: Name of the injected leading parameter.
        authorized: Marks that the HTTP dependency approved this request.
        audit: Logger that records classifications.
        denied_status: Status returned for a refused request.

    """

    flag: Final[str] = "local_accessed"
    authorized: Final[ContextVar[bool]] = ContextVar(
        "local_access_authorized",
        default=False,
    )
    audit: Final[str] = "local_access.audit"
    denied_status: Final[int] = 404


def decide(*, request: Request, policy: LanPolicy) -> LanDecision:
    """Classify a request from its socket peer and vouched destination.

    Args:
        request: Incoming request.
        policy: Policy to enforce.

    Returns:
        The decision; forwarding headers are never consulted.

    """
    scope: Scope = request.scope
    extensions: dict[str, ExtensionData] | None = cast(
        typ="dict[str, ExtensionData] | None",
        val=scope.get("extensions"),
    )
    vouched: ExtensionData = (
        extensions.get(TransportConstants.extension)
        if isinstance(extensions, dict)
        else None
    )
    return classify(
        peer=None if request.client is None else request.client.host,
        destination=vouched if isinstance(vouched, str) else None,
        policy=policy,
    )


def _dependency(
    *,
    policy: LanPolicy,
    required: bool,
) -> Callable[[Request], Awaitable[bool]]:
    """Build the policy-specific dependency for route registration.

    Args:
        policy: Policy to enforce.
        required: Whether non-LAN requests are refused.

    Returns:
        An async FastAPI dependency returning the classification.

    """

    async def resolve(request: Request) -> bool:
        """Classify an HTTP request; optionally deny non-LAN requests.

        Args:
            request: Incoming request.

        Returns:
            Whether the request is a verified LAN request.

        Raises:
            HTTPException: A 404 when LAN access is required but absent.

        """
        decision: LanDecision = decide(request=request, policy=policy)
        audit: Logger = getLogger(name=GuardConstants.audit)
        audit.info(
            "LAN classification: %s; required=%s",
            decision.reason,
            required,
        )
        if required and not decision.local_accessed:
            raise HTTPException(
                status_code=GuardConstants.denied_status,
                detail="Not Found",
            )
        if required:
            _ = GuardConstants.authorized.set(True)
        return decision.local_accessed

    return resolve


def check_signature(*, function: Endpoint) -> Signature:
    """Validate the leading ``local_accessed: bool`` parameter.

    Args:
        function: Endpoint to inspect.

    Returns:
        The endpoint's signature.

    Raises:
        LocalAccessError: When the first parameter is missing or wrong.

    """
    original: Signature = signature(obj=function)
    parameters: list[Parameter] = list(original.parameters.values())
    if not parameters or parameters[0].name != GuardConstants.flag:
        msg: str = "First parameter must be local_accessed: bool"
        raise LocalAccessError(msg)
    first: Parameter = parameters[0]
    if (
        first.kind
        not in {Parameter.POSITIONAL_OR_KEYWORD, Parameter.KEYWORD_ONLY}
        or first.default is not Parameter.empty
    ):
        msg = (
            "local_accessed must be a required keyword or positional parameter"
        )
        raise LocalAccessError(msg)
    if first.kind is Parameter.KEYWORD_ONLY and len(parameters) != 1:
        msg = "Keyword-only local_accessed must be the sole parameter"
        raise LocalAccessError(msg)
    if first.annotation not in {bool, "bool"}:
        msg = "local_accessed must be annotated as bool"
        raise LocalAccessError(msg)
    return original


@overload
def inject_local[R](
    endpoint: KeywordFlagEndpoint[R],
    /,
) -> Callable[[], R]: ...
@overload
def inject_local[**P, R](
    endpoint: Callable[Concatenate[bool, P], R],
    /,
) -> Callable[P, R]: ...
@overload
def inject_local(
    *,
    required: bool = False,
    policy: LanPolicy | None = None,
) -> LocalDecorator: ...
def inject_local(
    endpoint: Endpoint | None = None,
    *,
    required: bool = False,
    policy: LanPolicy | None = None,
) -> Endpoint:
    """Inject a leading ``local_accessed: bool`` into a FastAPI endpoint.

    The injected bool may be the sole keyword-only parameter, or the
    leading positional-or-keyword parameter for backward compatibility.
    Direct Python calls fail closed by supplying ``False``; with
    ``required=True`` they raise :class:`PermissionError`. FastAPI resolves
    the flag from a signature-level dependency, never from query input.

    Args:
        endpoint: Endpoint when used as a bare decorator.
        required: Refuse requests that are not verified LAN requests.
        policy: Policy to enforce; discovered from the host when omitted.

    Returns:
        The wrapped endpoint, or a decorator when called with options.

    """
    chosen: LanPolicy | None = policy

    def decorate(function: Endpoint) -> Endpoint:
        """Wrap one endpoint.

        Args:
            function: Endpoint taking ``local_accessed`` first.

        Returns:
            The endpoint with the flag hidden from its public signature.

        """
        nonlocal chosen
        original: Signature = check_signature(function=function)
        if chosen is None:
            chosen = LanPolicy.discover()
        parameters: list[Parameter] = list(original.parameters.values())
        first: Parameter = parameters[0]
        injected: Parameter = first.replace(
            annotation=Annotated[
                bool,
                Depends(
                    dependency=_dependency(policy=chosen, required=required),
                ),
            ],
        )
        wrapper: Endpoint = _wrap(
            function=function,
            required=required,
            keyword_only=first.kind is Parameter.KEYWORD_ONLY,
        )
        vars(wrapper)["__signature__"] = original.replace(
            parameters=[injected, *parameters[1:]],
        )
        return wrapper

    return decorate if endpoint is None else decorate(function=endpoint)


def _refuse_direct(*, required: bool) -> None:
    """Refuse a direct call to a protected endpoint.

    Args:
        required: Whether the endpoint is protected.

    Raises:
        PermissionError: When protected and not approved over HTTP.

    """
    if required and not GuardConstants.authorized.get():
        msg: str = "Protected endpoint requires HTTP authorization"
        raise PermissionError(msg)


def _wrap[**P, R](
    *,
    function: Callable[Concatenate[bool, P], R] | KeywordFlagEndpoint[R],
    required: bool,
    keyword_only: bool,
) -> Callable[P, R]:
    """Wrap an endpoint while preserving its parameter and result types.

    Args:
        function: Endpoint with the injected leading access flag.
        required: Whether direct calls are refused.
        keyword_only: Whether the injected flag is keyword-only.

    Returns:
        A callable omitting the injected flag from its public type.

    """
    callable_source: Callable[..., R] = cast(
        typ="Callable[..., R]",
        val=function,
    )
    if iscoroutinefunction(obj=function):
        # The coroutine check establishes the async branch at runtime.
        async_function: Callable[Concatenate[bool, P], Awaitable[R]] = cast(
            typ="Callable[Concatenate[bool, P], Awaitable[R]]",
            val=function,
        )
        keyword_async: KeywordFlagEndpoint[Awaitable[R]] = cast(
            typ="KeywordFlagEndpoint[Awaitable[R]]",
            val=function,
        )

        @wraps(wrapped=callable_source)
        async def run_async(*args: P.args, **kwargs: P.kwargs) -> R:
            """Execute a verified asynchronous endpoint.

            Args:
                *args: Original positional parameters.
                **kwargs: Original keyword parameters and injected flag.

            Returns:
                Awaited endpoint result.

            """
            flag: bool = cast(
                typ="bool",
                val=kwargs.pop(GuardConstants.flag, False),
            )
            _refuse_direct(required=required)
            try:
                return await (
                    keyword_async(local_accessed=flag)
                    if keyword_only
                    else async_function(flag, *args, **kwargs)
                )
            finally:
                if required:
                    _ = GuardConstants.authorized.set(False)

        return cast(typ="Callable[P, R]", val=run_async)
    positional_sync: Callable[Concatenate[bool, P], R] = cast(
        typ="Callable[Concatenate[bool, P], R]",
        val=function,
    )
    keyword_sync: KeywordFlagEndpoint[R] = cast(
        typ="KeywordFlagEndpoint[R]",
        val=function,
    )

    @wraps(wrapped=callable_source)
    def run_sync(*args: P.args, **kwargs: P.kwargs) -> R:
        """Execute a verified synchronous endpoint.

        Args:
            *args: Original positional parameters.
            **kwargs: Original keyword parameters and injected flag.

        Returns:
            Synchronous endpoint result.

        """
        flag: bool = cast(
            typ="bool",
            val=kwargs.pop(GuardConstants.flag, False),
        )
        _refuse_direct(required=required)
        try:
            return (
                keyword_sync(local_accessed=flag)
                if keyword_only
                else positional_sync(flag, *args, **kwargs)
            )
        finally:
            if required:
                _ = GuardConstants.authorized.set(False)

    return run_sync


def add_local_route(
    *,
    app: FastAPI | APIRouter,
    path: str,
    endpoint: Endpoint,
    methods: list[str] | None = None,
) -> None:
    """Register a decorated endpoint through ``add_api_route``.

    Args:
        app: Application or router receiving the route.
        path: URL path.
        endpoint: Endpoint wrapped by :func:`inject_local`.
        methods: HTTP methods; ``GET`` when omitted.

    """
    app.add_api_route(
        path=path,
        endpoint=endpoint,
        methods=["GET"] if methods is None else methods,
    )
