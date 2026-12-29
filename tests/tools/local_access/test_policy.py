# Copyright (c) 2026 Project contributors.
"""Tests for LAN policy parsing and classification."""

from __future__ import annotations

from socket import AF_INET, SOCK_STREAM, AddressFamily, SocketKind
from textwrap import dedent
from typing import TYPE_CHECKING, Final, final

import pytest
from local_access import policy as policy_module
from local_access.errors import LocalAccessError
from local_access.policy import (
    LanDecision,
    LanPolicy,
    PolicyConstants,
    classify,
    interface_addresses,
)

from .helpers import check, expect

if TYPE_CHECKING:
    from pathlib import Path


@final
class Constants:
    """Group the fixtures of this module.

    Attributes:
        host: Address of the listener.
        router: Address of the router fronting the tunnel.
        client: A LAN client.

    """

    host: Final[str] = "192.168.1.23"
    router: Final[str] = "192.168.1.1"
    client: Final[str] = "192.168.1.50"


def _policy() -> LanPolicy:
    """Build the standard test policy.

    Returns:
        A /24 policy excluding the router and the host.

    """
    return LanPolicy.from_values(
        networks=["192.168.1.0/24"],
        destinations=[Constants.host],
        excluded_peers=[Constants.router, Constants.host],
    )


@pytest.mark.parametrize(
    argnames=("peer", "destination", "local", "reason"),
    argvalues=[
        (Constants.client, Constants.host, True, PolicyConstants.direct_lan),
        (None, Constants.host, False, PolicyConstants.missing_peer),
        ("nonsense", Constants.host, False, PolicyConstants.invalid_peer),
        (
            Constants.router,
            Constants.host,
            False,
            PolicyConstants.peer_not_allowed,
        ),
        ("10.0.0.5", Constants.host, False, PolicyConstants.peer_not_allowed),
        (
            Constants.client,
            None,
            False,
            PolicyConstants.destination_unverified,
        ),
        (Constants.client, "junk", False, PolicyConstants.invalid_destination),
        (
            Constants.client,
            "192.168.1.99",
            False,
            PolicyConstants.destination_not_allowed,
        ),
    ],
)
def test_classification_fails_closed(
    peer: str | None,
    destination: str | None,
    *,
    local: bool,
    reason: str,
) -> None:
    """Only a vouched destination and an allowed peer are local.

    Args:
        peer: Connected client address.
        destination: Vouched destination.
        local: Expected classification.
        reason: Expected reason.

    """
    decision: policy_module.LanDecision = classify(
        peer=peer,
        destination=destination,
        policy=_policy(),
    )
    expect(
        actual=(decision.local_accessed, decision.reason),
        expected=(local, reason),
    )


def test_zone_suffixes_are_ignored() -> None:
    """An IPv6 zone identifier does not break parsing."""
    policy: LanPolicy = LanPolicy.from_values(
        networks=["fd00::/8"],
        destinations=["fd00::1"],
    )
    decision: LanDecision = classify(
        peer="fd00::5%en0",
        destination="fd00::1",
        policy=policy,
    )
    check(condition=decision.local_accessed, reason="zone suffix rejected")


@pytest.mark.parametrize(
    argnames=("networks", "destinations"),
    argvalues=[([], [Constants.host]), (["192.168.1.0/24"], [])],
)
def test_empty_policies_are_rejected(
    networks: list[str],
    destinations: list[str],
) -> None:
    """A policy needs networks and destinations.

    Args:
        networks: Candidate networks.
        destinations: Candidate destinations.

    """
    with pytest.raises(expected_exception=LocalAccessError, match="nonempty"):
        _ = LanPolicy.from_values(networks=networks, destinations=destinations)


def test_discover_keeps_private_unicast_addresses() -> None:
    """Loopback, link-local and public addresses are dropped."""
    policy: LanPolicy = LanPolicy.discover(
        addresses=["127.0.0.1", "169.254.1.1", "8.8.8.8", Constants.host],
    )
    expect(
        actual=[str(object=a) for a in policy.destinations],
        expected=[Constants.host],
    )
    expect(actual=len(policy.excluded_peers), expected=1)


def test_discover_without_private_addresses_fails() -> None:
    """No usable interface address is an error."""
    with pytest.raises(
        expected_exception=LocalAccessError,
        match="No private",
    ):
        _ = LanPolicy.discover(addresses=["127.0.0.1"])


def test_policy_loads_from_pyproject(tmp_path: Path) -> None:
    """The ``[tool.local_access]`` table configures the policy.

    Args:
        tmp_path: Isolated workspace.

    """
    path: Path = tmp_path / "pyproject.toml"
    _ = path.write_text(
        data=(
            dedent(
                text="""\
    [tool.local_access]
    networks = ["192.168.1.0/24"]
    destinations = ["192.168.1.23"]
    excluded_peers = ["192.168.1.1", 7]
    """,
            )
        ),
        encoding="utf-8",
    )
    policy: LanPolicy = LanPolicy.from_pyproject(path=path)
    expect(actual=len(policy.excluded_peers), expected=1)
    other: Path = tmp_path / "other.toml"
    _ = other.write_text(data="tool = 3\n", encoding="utf-8")
    with pytest.raises(expected_exception=LocalAccessError):
        _ = LanPolicy.from_pyproject(path=other)


def test_interface_addresses_resolve_the_host_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only IP families are returned, and lookup errors yield nothing.

    Args:
        monkeypatch: Fixture patching the resolver.

    """
    records: list[
        tuple[AddressFamily, SocketKind, int, str, tuple[str, int]]
        | tuple[int, SocketKind, int, str, tuple[str, int]]
    ] = [
        (AF_INET, SOCK_STREAM, 6, "", ("192.168.1.23", 0)),
        (99, SOCK_STREAM, 6, "", ("ignored", 0)),
    ]

    def addr_info(
        **_: object,
    ) -> list[
        tuple[AddressFamily, SocketKind, int, str, tuple[str, int]]
        | tuple[int, SocketKind, int, str, tuple[str, int]]
    ]:
        """Return the test records.

        Args:
            **_: Unused parameters.

        Returns:
            The test records.

        """
        return records

    monkeypatch.setattr(
        target=policy_module,
        name="getaddrinfo",
        value=addr_info,
    )
    expect(actual=interface_addresses(), expected=["192.168.1.23"])

    def fail(**_: object) -> None:
        """Simulate a resolver failure.

        Args:
            **_: Unused resolver arguments.

        Raises:
            OSError: Always.

        """
        raise OSError

    monkeypatch.setattr(target=policy_module, name="getaddrinfo", value=fail)
    expect(actual=interface_addresses(), expected=[])
