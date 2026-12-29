# Copyright (c) 2026 MultiTunnel contributors.
"""Bounded OpenTelemetry-compatible trace contexts.

Bounded OpenTelemetry-compatible trace contexts and safe request
correlation.
"""

from __future__ import annotations

from dataclasses import dataclass
from re import fullmatch
from secrets import token_hex
from typing import Final, final


@final
class Constants:
    """W3C trace-context validation limits.

    Attributes:
        traceparent: Strict W3C traceparent version-00 wire format.

    """

    traceparent: Final[str] = r"00-[0-9a-f]{32}-[0-9a-f]{16}-0[01]"


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class Trace:
    """Validated request trace/span identifiers.

    Attributes:
        trace_id: Hexadecimal trace identifier.
        span_id: Hexadecimal span identifier.
        sampled: Whether the trace is sampled.

    """

    trace_id: str
    span_id: str
    sampled: bool

    @property
    def header(self) -> str:
        """Serialize a standards-conformant outbound traceparent value.

        Returns:
            W3C traceparent string.

        """
        return f"00-{self.trace_id}-{self.span_id}-{
            '01' if self.sampled else '00'
        }"


def trace_from_header(*, incoming: str) -> Trace:
    """Propagate a validated trace ID with a newly generated child span.

    Args:
        incoming: Untrusted incoming traceparent header.

    Returns:
        Child trace context, or a fresh root on invalid input.

    """
    if (
        fullmatch(pattern=Constants.traceparent, string=incoming) is not None
        and incoming[3:35] != "0" * 32
        and incoming[36:52] != "0" * 16
    ):
        return Trace(
            trace_id=incoming[3:35],
            span_id=token_hex(nbytes=8),
            sampled=incoming.endswith("01"),
        )
    return Trace(
        trace_id=token_hex(nbytes=16),
        span_id=token_hex(nbytes=8),
        sampled=True,
    )
