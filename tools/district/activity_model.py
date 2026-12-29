# Copyright (c) 2026 Project contributors.
"""Typed values shared by District Activity sampling and queries."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class ActivityMetric(StrEnum):
    """Metrics persisted for every observed process.

    Attributes:
        cpu: Processor utilisation metric.
        memory: Resident memory metric.
        disk: Disk I/O throughput metric.
        network: Socket and listener metric.

    """

    cpu = "cpu"
    memory = "memory"
    disk = "disk"
    network = "network"


class ProcessState(StrEnum):
    """Lifecycle states visible in the Activity process tree.

    Attributes:
        running: The process is alive and sampling.
        exited: The process finished normally.
        lost: The process vanished before a clean exit was recorded.

    """

    running = "running"
    exited = "exited"
    lost = "lost"


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessKey:
    """Identify one process instance without confusing reused PIDs.

    Attributes:
        session_uuid: Owning session identifier.
        pid: Operating-system process identifier.
        started_token: Start-time token disambiguating PID reuse.

    """

    session_uuid: str
    pid: int
    started_token: str

    @property
    def value(self) -> str:
        """Return the stable wire representation.

        Returns:
            The ``session_uuid:pid:started_token`` key string.

        """
        return f"{self.session_uuid}:{self.pid}:{self.started_token}"


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessSample:
    """One timestamped process sensor observation.

    Attributes:
        key: Stable process identity.
        session_id: Owning District session identifier.
        parent_pid: Parent process identifier.
        name: Short process name.
        command: Full command line.
        t_ms: Observation timestamp in milliseconds.
        cpu_milli: CPU usage in milli-cores.
        rss_bytes: Resident set size in bytes.
        vms_bytes: Virtual memory size in bytes.
        read_bytes: Cumulative bytes read.
        write_bytes: Cumulative bytes written.
        connections: Remote endpoints of open connections.
        listening_ports: Local ports the process listens on.
        state: Lifecycle state at observation time.

    """

    key: ProcessKey
    session_id: str
    parent_pid: int
    name: str
    command: str
    t_ms: int
    cpu_milli: int
    rss_bytes: int
    vms_bytes: int
    read_bytes: int
    write_bytes: int
    connections: tuple[str, ...]
    listening_ports: tuple[int, ...]
    state: ProcessState = ProcessState.running


@dataclass(frozen=True, slots=True, kw_only=True)
class ActivityQuery:
    """Bounded Activity history query.

    Attributes:
        from_ms: Inclusive range start in milliseconds.
        to_ms: Inclusive range end in milliseconds.
        max_points: Maximum number of points to return.

    """

    from_ms: int
    to_ms: int
    max_points: int = 600
