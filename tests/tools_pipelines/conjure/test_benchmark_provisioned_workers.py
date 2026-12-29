"""Tests for the provisioned Conjure worker benchmark pipeline."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from json import loads
from pathlib import Path
from typing import TYPE_CHECKING, Final

import pytest

from tests.tools.conjure.helpers import check, expect
from tools.conjure.worker_bowman import MachineAction, MachineRef
from tools_pipelines.conjure import (
    benchmark_payload,
    benchmark_provisioned_workers,
)
from tools_pipelines.conjure.benchmark_provisioned_workers import (
    TARGETS,
    ActionGateway,
    BenchmarkConfig,
    BenchmarkReport,
    BenchmarkRunner,
    BenchmarkTarget,
    Constants,
    WorkerBenchmark,
    select_targets,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from tools.bowman.uri import URIValue, URIValues
    from tools.conjure.qemu_images import Json


class TickClock:
    """Return deterministic one-second monotonic ticks."""

    _value: int

    def __init__(self) -> None:
        """Initialize the clock before its first tick."""
        self._value = -1_000_000_000

    def __call__(self) -> int:
        """Return the next monotonic tick.

        Returns:
            Nanoseconds advanced by one second per call.

        """
        self._value += 1_000_000_000
        return self._value


class WallClock:
    """Return deterministic increasing UTC timestamps."""

    _calls: int
    _start: Final[datetime]

    def __init__(self) -> None:
        """Initialize the fixed UTC clock."""
        self._calls = 0
        self._start = datetime(year=2026, month=10, day=29, tzinfo=UTC)

    def __call__(self) -> datetime:
        """Return the next wall-clock value.

        Returns:
            Fixed start plus the call count in seconds.

        """
        value: datetime = self._start + timedelta(seconds=self._calls)
        self._calls += 1
        return value


class FakeGateway:
    """Simulate machine actions without starting real workers.

    Attributes:
        actions: Ordered worker identifiers and lifecycle actions.

    """

    actions: list[tuple[str, MachineAction]]
    _failed_targets: frozenset[str]

    def __init__(
        self,
        *,
        failed_targets: frozenset[str] = frozenset(),
    ) -> None:
        """Create the deterministic gateway.

        Args:
            failed_targets: Target identifiers whose execution must fail.

        """
        self.actions = []
        self._failed_targets = failed_targets

    def perform(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        arguments: URIValues | None = None,
    ) -> Json:
        """Record an action and emulate its relevant side effect.

        Args:
            machine: Worker reference under test.
            action: Requested lifecycle operation.
            arguments: Action operands.

        Returns:
            Serializable fake action result.

        Raises:
            RuntimeError: When the target is configured to fail execution.
            ValueError: When download operands are invalid.

        """
        identifier: str = f"{machine.image}-{machine.backend}"
        self.actions.append((identifier, action))
        if action is MachineAction.execute:
            if identifier in self._failed_targets:
                msg: str = f"synthetic failure for {identifier}"
                raise RuntimeError(msg)
            return {"return_code": 0, "stdout": "", "stderr": ""}
        if action is MachineAction.download:
            destination: str = self._required_text(
                arguments=arguments,
                name="destination",
            )
            Path(destination).write_text(
                data=(
                    f"target={identifier}\n"
                    "python=3.13.9\n"
                    "platform=test-platform\n"
                    "status=ok\n"
                ),
                encoding="utf-8",
            )
            return {"status": "downloaded"}
        return {"status": action.value}

    @staticmethod
    def _required_text(*, arguments: URIValues | None, name: str) -> str:
        """Read one required fake action operand.

        Args:
            arguments: Optional action operands.
            name: Required operand name.

        Returns:
            Non-empty string operand.

        Raises:
            ValueError: When the operand is absent or invalid.

        """
        value: URIValue = (
            arguments.get(name) if arguments is not None else None
        )
        if not isinstance(value, str) or not value:
            msg: str = f"missing fake operand: {name}"
            raise ValueError(msg)
        return value


class CleanupFailureGateway(FakeGateway):
    """Fail both snapshot restoration and final worker stopping."""

    def perform(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        arguments: URIValues | None = None,
    ) -> Json:
        """Execute normal actions and reject both cleanup actions.

        Args:
            machine: Worker reference under test.
            action: Requested lifecycle operation.
            arguments: Action operands.

        Returns:
            Serializable fake action result for non-cleanup actions.

        Raises:
            RuntimeError: When restoration or stopping is requested.

        """
        if action in (MachineAction.restore, MachineAction.stop):
            msg: str = f"synthetic cleanup failure: {action.value}"
            raise RuntimeError(msg)
        return super().perform(
            machine=machine,
            action=action,
            arguments=arguments,
        )


class FakeBenchmarkRunner:
    """Return a successful empty report from the CLI composition root."""

    _config: BenchmarkConfig
    _gateway: ActionGateway
    _monotonic_clock: Callable[[], int]
    _wall_clock: Callable[[], datetime]

    def __init__(
        self,
        *,
        config: BenchmarkConfig,
        gateway: ActionGateway,
        monotonic_clock: Callable[[], int],
        wall_clock: Callable[[], datetime],
    ) -> None:
        """Capture composition-root dependencies used by the fake report.

        Args:
            config: Parsed benchmark configuration.
            gateway: Authorized action gateway.
            monotonic_clock: Duration clock dependency.
            wall_clock: UTC report clock dependency.

        """
        self._config = config
        self._gateway = gateway
        self._monotonic_clock = monotonic_clock
        self._wall_clock = wall_clock

    def run(self) -> BenchmarkReport:
        """Return a deterministic successful report.

        Returns:
            Empty report proving CLI wiring without starting workers.

        """
        now: datetime = self._wall_clock()
        return BenchmarkReport(
            started_at=now,
            completed_at=now,
            images=self._config.images,
            output=self._config.output,
            results=(),
        )


def _config(
    *,
    tmp_path: Path,
    targets: tuple[BenchmarkTarget, ...],
    stop_workers: bool = True,
) -> BenchmarkConfig:
    """Create one isolated benchmark configuration.

    Args:
        tmp_path: Isolated test directory.
        targets: Ordered target subset.
        stop_workers: Whether cleanup stops restored workers.

    Returns:
        Deterministic benchmark configuration.

    """
    return BenchmarkConfig(
        images=tmp_path / "images",
        output=tmp_path / "results",
        payload=Constants.payload,
        snapshot="clean-state",
        stop_workers=stop_workers,
        targets=targets,
    )


def test_runner_completes_download_restore_and_stop(tmp_path: Path) -> None:
    """A successful workflow restores its snapshot before stopping.

    Args:
        tmp_path: Isolated benchmark workspace.

    """
    target: BenchmarkTarget = TARGETS[0]
    gateway: FakeGateway = FakeGateway()
    report: BenchmarkReport = BenchmarkRunner(
        config=_config(tmp_path=tmp_path, targets=(target,)),
        gateway=gateway,
        monotonic_clock=TickClock(),
        wall_clock=WallClock(),
    ).run()
    check(condition=report.success, reason="expected successful report")
    expect(actual=len(report.results), expected=1)
    result: WorkerBenchmark = report.results[0]
    check(condition=result.success, reason="expected successful target")
    check(
        condition=result.result_path is not None,
        reason="expected downloaded result path",
    )
    check(
        condition=result.result_sha256 is not None,
        reason="expected downloaded result digest",
    )
    expect(
        actual=[action for _, action in gateway.actions],
        expected=[
            MachineAction.use,
            MachineAction.snapshot,
            MachineAction.upload,
            MachineAction.execute,
            MachineAction.download,
            MachineAction.restore,
            MachineAction.stop,
        ],
    )
    expect(
        actual=[timing.name for timing in result.steps],
        expected=[
            "start",
            "snapshot",
            "upload",
            "execute",
            "download",
            "restore",
            "stop",
        ],
    )
    report_path: Path = tmp_path / "results" / "benchmark.json"
    decoded: Json = loads(s=report_path.read_text(encoding="utf-8"))
    decoded_object: dict[str, Json] = (
        decoded if isinstance(decoded, dict) else {}
    )
    expect(actual=decoded_object.get("success"), expected=True)


def test_failure_restores_stops_and_continues(tmp_path: Path) -> None:
    """A failed target is restored and stopped before the next target runs.

    Args:
        tmp_path: Isolated benchmark workspace.

    """
    targets: tuple[BenchmarkTarget, ...] = (TARGETS[0], TARGETS[4])
    gateway: FakeGateway = FakeGateway(
        failed_targets=frozenset({targets[0].identifier}),
    )
    report: BenchmarkReport = BenchmarkRunner(
        config=_config(tmp_path=tmp_path, targets=targets),
        gateway=gateway,
        monotonic_clock=TickClock(),
        wall_clock=WallClock(),
    ).run()
    check(condition=not report.success, reason="expected partial failure")
    expect(actual=len(report.results), expected=2)
    check(
        condition=not report.results[0].success,
        reason="first target must fail",
    )
    check(
        condition=report.results[1].success,
        reason="second target must still complete",
    )
    first_actions: list[MachineAction] = [
        action
        for identifier, action in gateway.actions
        if identifier == targets[0].identifier
    ]
    expect(
        actual=first_actions[-2:],
        expected=[MachineAction.restore, MachineAction.stop],
    )


def test_keep_running_still_restores_snapshot(tmp_path: Path) -> None:
    """Keeping a worker running never skips snapshot restoration.

    Args:
        tmp_path: Isolated benchmark workspace.

    """
    gateway: FakeGateway = FakeGateway()
    report: BenchmarkReport = BenchmarkRunner(
        config=_config(
            tmp_path=tmp_path,
            targets=(TARGETS[5],),
            stop_workers=False,
        ),
        gateway=gateway,
        monotonic_clock=TickClock(),
        wall_clock=WallClock(),
    ).run()
    check(condition=report.success, reason="expected successful report")
    actions: list[MachineAction] = [action for _, action in gateway.actions]
    check(
        condition=MachineAction.restore in actions,
        reason="snapshot restoration is mandatory",
    )
    check(
        condition=MachineAction.stop not in actions,
        reason="keep-running must omit stop",
    )


def test_cleanup_failures_are_combined(tmp_path: Path) -> None:
    """Restore and stop failures are both retained in the result.

    Args:
        tmp_path: Isolated benchmark workspace.

    """
    report: BenchmarkReport = BenchmarkRunner(
        config=_config(tmp_path=tmp_path, targets=(TARGETS[4],)),
        gateway=CleanupFailureGateway(),
        monotonic_clock=TickClock(),
        wall_clock=WallClock(),
    ).run()
    result: WorkerBenchmark = report.results[0]
    check(condition=not result.success, reason="cleanup must fail the result")
    check(condition=result.error is not None, reason="expected cleanup detail")
    error: str = result.error or ""
    check(
        condition="restore" in error and "stop" in error,
        reason="both cleanup failures must be retained",
    )


def test_missing_payload_is_rejected(tmp_path: Path) -> None:
    """A missing upload payload fails before any worker action.

    Args:
        tmp_path: Isolated benchmark workspace.

    """
    config: BenchmarkConfig = BenchmarkConfig(
        images=tmp_path / "images",
        output=tmp_path / "results",
        payload=tmp_path / "missing.py",
        snapshot="clean-state",
        stop_workers=True,
        targets=(TARGETS[0],),
    )
    with pytest.raises(
        expected_exception=FileNotFoundError,
        match=r"missing\.py",
    ):
        _ = BenchmarkRunner(
            config=config,
            gateway=FakeGateway(),
            monotonic_clock=TickClock(),
            wall_clock=WallClock(),
        ).run()


def test_main_composes_a_filtered_benchmark(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The CLI builds its manager, defaults output, and returns success.

    Args:
        tmp_path: Isolated image root.
        monkeypatch: Runtime composition-root replacement fixture.

    """
    monkeypatch.setattr(
        target=benchmark_provisioned_workers,
        name="BenchmarkRunner",
        value=FakeBenchmarkRunner,
    )
    status: int = benchmark_provisioned_workers.main(
        arguments=[
            "--images",
            str(object=tmp_path),
            "--target",
            "linux-arm64-qemu",
            "--keep-running",
        ],
    )
    expect(actual=status, expected=0)


def test_payload_and_target_selection(tmp_path: Path) -> None:
    """The uploaded payload writes evidence and target filters stay ordered.

    Args:
        tmp_path: Isolated payload output directory.

    """
    output: Path = tmp_path / "payload.txt"
    status: int = benchmark_payload.main(
        arguments=[
            "--output",
            str(object=output),
            "--label",
            "linux-arm64-qemu",
        ],
    )
    expect(actual=status, expected=0)
    content: str = output.read_text(encoding="utf-8")
    check(
        condition="target=linux-arm64-qemu" in content,
        reason="payload must identify its target",
    )
    expect(actual=select_targets(values=None), expected=TARGETS)
    expect(
        actual=select_targets(
            values=["linux-amd64-docker", "linux-arm64-qemu"],
        ),
        expected=(TARGETS[0], TARGETS[5]),
    )
