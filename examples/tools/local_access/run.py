# Copyright (c) 2026 Project contributors.
"""Classify request peers against a local-access policy.

This example shows the deterministic core of ``local_access`` — the
decision FastAPI routes enforce before serving a request:

* :meth:`LanPolicy.from_values` parses CIDR networks, vouched listener
  addresses and excluded peers into a validated policy.
* :func:`classify` then answers one ``LanDecision`` per request from
  two untrusted-by-default facts: the socket peer address and the
  listener address an adapter vouched for.  Forwarding headers are
  deliberately never consulted — that is the whole security property.

Each case below prints the decision and its machine-readable reason.
"""

from __future__ import annotations

from sys import stdout

from local_access.policy import LanDecision, LanPolicy, classify


def _line(*, text: str) -> None:
    """Write one example output line.

    Args:
        text: Line body to write.

    """
    _ = stdout.write(text + "\n")


def main() -> int:
    """Run the classification demonstration.

    Returns:
        Exit status.

    """
    _line(text="== local_access: LAN classification ==")
    # Two trusted networks, one vouched listener address, and one peer
    # that is on the LAN subnet but administratively refused anyway.
    policy: LanPolicy = LanPolicy.from_values(
        networks=("192.168.1.0/24", "10.0.0.0/8"),
        destinations=("192.168.1.5",),
        excluded_peers=("192.168.1.99",),
    )
    _line(
        text=(
            "policy: networks=192.168.1.0/24,10.0.0.0/8 "
            "destinations=192.168.1.5 excluded=192.168.1.99"
        ),
    )
    cases: tuple[tuple[str | None, str | None, str], ...] = (
        ("192.168.1.42", "192.168.1.5", "LAN peer on a vouched listener"),
        ("10.0.3.7", "192.168.1.5", "peer in the second trusted range"),
        ("127.0.0.1", "192.168.1.5", "loopback peer"),
        ("192.168.1.99", "192.168.1.5", "peer on the exclusion list"),
        ("203.0.113.10", "192.168.1.5", "public internet peer"),
        ("192.168.1.42", "10.0.0.9", "unvouched destination address"),
        ("not-an-ip", "192.168.1.5", "malformed peer address"),
        (None, "192.168.1.5", "missing peer metadata"),
    )
    for peer, destination, label in cases:
        decision: LanDecision = classify(
            peer=peer,
            destination=destination,
            policy=policy,
        )
        _line(
            text=(
                f"{label:<40} peer={peer or '-':<15} "
                f"local={decision.local_accessed!s:<5} "
                f"reason={decision.reason}"
            ),
        )
    return 0
