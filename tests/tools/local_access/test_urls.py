# Copyright (c) 2026 Project contributors.
"""Tests for direct LAN URL selection."""

from __future__ import annotations

from local_access.policy import LanPolicy
from local_access.urls import format_host, lan_urls

from .helpers import expect


def test_urls_list_ipv4_before_ipv6() -> None:
    """Addresses are ordered, bracketed when IPv6, and carry the port."""
    policy: LanPolicy = LanPolicy.from_values(
        networks=["192.168.1.0/24", "fd00::/8"],
        destinations=["fd00::1", "192.168.1.9", "192.168.1.2"],
    )
    expect(
        actual=lan_urls(policy=policy, port=8765, scheme="https"),
        expected=(
            "https://192.168.1.2:8765",
            "https://192.168.1.9:8765",
            "https://[fd00::1]:8765",
        ),
    )


def test_format_host_brackets_only_ipv6() -> None:
    """IPv4 stays bare."""
    policy: LanPolicy = LanPolicy.from_values(
        networks=["10.0.0.0/8"],
        destinations=["10.0.0.1"],
    )
    (address,) = policy.destinations
    expect(actual=format_host(address=address), expected="10.0.0.1")
