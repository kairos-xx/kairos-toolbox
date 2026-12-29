# Copyright (c) 2026 Project contributors.
"""Fail-closed LAN detection so local clients can skip the public tunnel."""

from local_access.errors import LocalAccessError
from local_access.guard import add_local_route, decide, inject_local
from local_access.policy import (
    LanDecision,
    LanPolicy,
    classify,
    interface_addresses,
)
from local_access.transport import (
    ListenerProof,
    TransportConstants,
    UnixSocketProof,
    listener_diagnostics,
    private_listener,
    public_listener,
)
from local_access.urls import lan_urls

__all__: tuple[str, ...] = (
    "LanDecision",
    "LanPolicy",
    "ListenerProof",
    "LocalAccessError",
    "TransportConstants",
    "UnixSocketProof",
    "add_local_route",
    "classify",
    "decide",
    "inject_local",
    "interface_addresses",
    "lan_urls",
    "listener_diagnostics",
    "private_listener",
    "public_listener",
)
