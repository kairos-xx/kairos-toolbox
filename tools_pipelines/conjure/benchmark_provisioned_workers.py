"""Benchmark the complete Conjure workflow for every provisioned worker."""

from __future__ import annotations

from argparse import ArgumentParser, Namespace
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from importlib import import_module
from json import dumps
from pathlib import Path
from secrets import token_bytes
from sys import path, stdout
from time import monotonic_ns
from typing import TYPE_CHECKING, Final, Literal, Protocol, final

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

    from tools.bowman.errors import BowmanError
    from tools.bowman.uri import URIValues
    from tools.conjure.qemu_images import ExportError, Json
    from tools.conjure.worker_bowman import (
        BowmanActionResult,
        ConjureBowman,
        MachineAction,
        MachineRef,
    )
type WorkerBackend = Literal["qemu", "docker"]


@final
class Constants:
    """Group benchmark paths and schema values.

    Attributes:
        root: Repository root.
        images: Provisioned worker image root.
        payload: Python program uploaded to every worker.
        output_root: Default benchmark artifact root.
        schema_version: JSON report schema version.

    """

    root: Final[Path] = Path(__file__).resolve().parents[2]
    images: Final[Path] = (
        root / "artifacts" / "tools_pipelines" / "conjure" / "images"
    )
    payload: Final[Path] = Path(__file__).with_name(
        name="benchmark_payload.py",
    )
    output_root: Final[Path] = images / "benchmarks"
    schema_version: Final[int] = 1


if str(object=Constants.root) not in path:
    path.insert(0, str(object=Constants.root))
if not TYPE_CHECKING:
    _errors: Final[ModuleType] = import_module(name="tools.bowman.errors")
    _images: Final[ModuleType] = import_module(
        name="tools.conjure.qemu_images",
    )
    _bowman: Final[ModuleType] = import_module(
        name="tools.conjure.worker_bowman",
    )
    BowmanError: type[Exception] = _errors.BowmanError
    ConjureBowman: type = _bowman.ConjureBowman
    ExportError: type[Exception] = _images.ExportError
    MachineAction: type = _bowman.MachineAction
    MachineRef: type = _bowman.MachineRef


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkTarget:
    """Describe one provisioned image workflow.

    Attributes:
        image: Saved Conjure image name.
        backend: QEMU or Docker runtime.
        python_command: Guest interpreter command.

    """

    image: str
    backend: WorkerBackend
    python_command: str

    @property
    def identifier(self) -> str:
        """Return the stable report and worker identifier.

        Returns:
            Backend-qualified image identifier.

        """
        return f"{self.image}-{self.backend}"

    @property
    def worker_name(self) -> str:
        """Return the stable managed worker name.

        Returns:
            Benchmark worker identifier.

        """
        return f"benchmark-{self.identifier}"

    @property
    def remote_script(self) -> str:
        """Return the guest payload path.

        Returns:
            Absolute Docker path or SSH-home-relative QEMU path.

        """
        return (
            "/workspace/conjure_benchmark.py"
            if self.backend == "docker"
            else "conjure_benchmark.py"
        )

    @property
    def remote_result(self) -> str:
        """Return the guest result path.

        Returns:
            Absolute Docker path or SSH-home-relative QEMU path.

        """
        return (
            "/workspace/conjure_benchmark_result.txt"
            if self.backend == "docker"
            else "conjure_benchmark_result.txt"
        )


TARGETS: Final[tuple[BenchmarkTarget, ...]] = (
    BenchmarkTarget(
        image="linux-arm64",
        backend="qemu",
        python_command="python3",
    ),
    BenchmarkTarget(
        image="linux-amd64",
        backend="qemu",
        python_command="python3",
    ),
    BenchmarkTarget(
        image="windows-arm64",
        backend="qemu",
        python_command="python",
    ),
    BenchmarkTarget(
        image="windows-amd64",
        backend="qemu",
        python_command="python",
    ),
    BenchmarkTarget(
        image="linux-arm64",
        backend="docker",
        python_command="python",
    ),
    BenchmarkTarget(
        image="linux-amd64",
        backend="docker",
        python_command="python",
    ),
)


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkConfig:
    """Configure one benchmark run.

    Attributes:
        images: Provisioned image and worker-state root.
        output: Host directory receiving downloads and the JSON report.
        payload: Host Python script uploaded to every worker.
        snapshot: Snapshot name created and restored for each worker.
        stop_workers: Stop workers after snapshot restoration.
        targets: Ordered worker targets.

    """

    images: Path
    output: Path
    payload: Path
    snapshot: str
    stop_workers: bool
    targets: tuple[BenchmarkTarget, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class StepTiming:
    """Record one completed workflow step.

    Attributes:
        name: Stable step name.
        seconds: Elapsed monotonic duration.

    """

    name: str
    seconds: float

    def to_json(self) -> Json:
        """Serialize the timing.

        Returns:
            JSON-compatible timing object.

        """
        return {"name": self.name, "seconds": self.seconds}


@dataclass(frozen=True, slots=True, kw_only=True)
class WorkerBenchmark:
    """Report one target workflow.

    Attributes:
        target: Backend-qualified image identifier.
        worker: Managed worker name.
        success: Whether every required operation and cleanup succeeded.
        error: Stable failure detail, when unsuccessful.
        result_path: Downloaded host result path, when verified.
        result_sha256: Downloaded result digest, when verified.
        workflow_seconds: Activation through download duration.
        total_seconds: Full duration including restore and stop.
        steps: Ordered per-step timings.

    """

    target: str
    worker: str
    success: bool
    error: str | None
    result_path: Path | None
    result_sha256: str | None
    workflow_seconds: float
    total_seconds: float
    steps: tuple[StepTiming, ...]

    def to_json(self) -> Json:
        """Serialize one benchmark result.

        Returns:
            JSON-compatible result object.

        """
        return {
            "target": self.target,
            "worker": self.worker,
            "success": self.success,
            "error": self.error,
            "result_path": (
                str(object=self.result_path)
                if self.result_path is not None
                else None
            ),
            "result_sha256": self.result_sha256,
            "workflow_seconds": self.workflow_seconds,
            "total_seconds": self.total_seconds,
            "steps": [step.to_json() for step in self.steps],
        }


@dataclass(frozen=True, slots=True, kw_only=True)
class BenchmarkReport:
    """Report a complete ordered worker benchmark run.

    Attributes:
        started_at: UTC run start.
        completed_at: UTC report write time.
        images: Provisioned image root.
        output: Host benchmark output directory.
        results: Ordered target results.

    """

    started_at: datetime
    completed_at: datetime
    images: Path
    output: Path
    results: tuple[WorkerBenchmark, ...]

    @property
    def success(self) -> bool:
        """Return whether every target completed successfully.

        Returns:
            ``True`` only when all target workflows succeeded.

        """
        return all(result.success for result in self.results)

    def to_json(self) -> Json:
        """Serialize the complete report.

        Returns:
            Versioned JSON-compatible report object.

        """
        return {
            "schema_version": Constants.schema_version,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat(),
            "images": str(object=self.images),
            "output": str(object=self.output),
            "success": self.success,
            "results": [result.to_json() for result in self.results],
        }


class ActionGateway(Protocol):
    """Execute one authorized machine action."""

    def perform(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        arguments: URIValues | None = None,
    ) -> Json:
        """Execute one action and return its serializable result.

        Args:
            machine: Saved image and worker identity.
            action: Authorized lifecycle operation.
            arguments: Action operands.

        Returns:
            Serializable Conjure operation result.

        """


@final
class BowmanGateway:
    """Authorize every benchmark operation through Bowman."""

    _manager: ConjureBowman

    def __init__(self, *, manager: ConjureBowman) -> None:
        """Create the action gateway.

        Args:
            manager: Signed Conjure machine-action manager.

        """
        self._manager = manager

    def perform(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        arguments: URIValues | None = None,
    ) -> Json:
        """Sign, validate, consume, and execute one machine action.

        Args:
            machine: Saved image and worker identity.
            action: Authorized lifecycle operation.
            arguments: Action operands.

        Returns:
            Serializable Conjure operation result.

        """
        uri: str = self._manager.create_uri(
            machine=machine,
            action=action,
            arguments=arguments,
            subject="provisioned-worker-benchmark",
        )
        result: BowmanActionResult = self._manager.execute_uri(uri=uri)
        return result.data


@final
class BenchmarkRunner:
    """Own the sequential benchmark and cleanup lifecycle."""

    _config: BenchmarkConfig
    _gateway: ActionGateway
    _monotonic_ns: Callable[[], int]
    _wall_clock: Callable[[], datetime]

    def __init__(
        self,
        *,
        config: BenchmarkConfig,
        gateway: ActionGateway,
        monotonic_clock: Callable[[], int],
        wall_clock: Callable[[], datetime],
    ) -> None:
        """Create a deterministic benchmark runner.

        Args:
            config: Images, outputs, snapshot, and targets.
            gateway: Authorized machine-action gateway.
            monotonic_clock: Injected nanosecond duration clock.
            wall_clock: Injected UTC report clock.

        """
        self._config = config
        self._gateway = gateway
        self._monotonic_ns = monotonic_clock
        self._wall_clock = wall_clock

    def run(self) -> BenchmarkReport:
        """Benchmark every configured target and write progress atomically.

        Returns:
            Complete ordered benchmark report.

        Raises:
            FileNotFoundError: When the payload script is missing.

        """
        if not self._config.payload.is_file():
            raise FileNotFoundError(self._config.payload)
        self._config.output.mkdir(parents=True, exist_ok=True)
        started_at: datetime = self._wall_clock()
        results: list[WorkerBenchmark] = []
        for target in self._config.targets:
            results.append(self._run_target(target=target))
            self._write_report(
                report=BenchmarkReport(
                    started_at=started_at,
                    completed_at=self._wall_clock(),
                    images=self._config.images,
                    output=self._config.output,
                    results=tuple(results),
                ),
            )
        return BenchmarkReport(
            started_at=started_at,
            completed_at=self._wall_clock(),
            images=self._config.images,
            output=self._config.output,
            results=tuple(results),
        )

    @staticmethod
    def _command(*, target: BenchmarkTarget) -> str:
        """Render the controlled guest payload command.

        Args:
            target: Worker interpreter and remote paths.

        Returns:
            Guest command using only fixed target declarations.

        """
        return (
            f"{target.python_command} {target.remote_script} "
            f"--output {target.remote_result} --label {target.identifier}"
        )

    @staticmethod
    def _validate_execution(*, data: Json) -> None:
        """Validate the signed command result.

        Args:
            data: Bowman command result.

        Raises:
            ValueError: When execution metadata is missing or unsuccessful.

        """
        if not isinstance(data, dict) or data.get("return_code") != 0:
            msg: str = (
                "Benchmark payload command did not complete successfully"
            )
            raise ValueError(msg)

    @staticmethod
    def _validate_download(*, target: BenchmarkTarget, path: Path) -> str:
        """Validate and digest one downloaded result.

        Args:
            target: Expected target identity.
            path: Downloaded host file.

        Returns:
            SHA-256 digest of the verified result.

        Raises:
            ValueError: When the payload evidence is incomplete or mismatched.

        """
        content: str = path.read_text(encoding="utf-8")
        required: tuple[str, ...] = (
            f"target={target.identifier}",
            "python=",
            "platform=",
            "status=ok",
        )
        if not all(marker in content for marker in required):
            msg: str = f"Invalid benchmark result for {target.identifier}"
            raise ValueError(msg)
        return sha256(data=content.encode(encoding="utf-8")).hexdigest()

    @staticmethod
    def _merge_error(*, current: str | None, failure: Exception) -> str:
        """Combine workflow and cleanup failures without losing either.

        Args:
            current: Existing failure detail.
            failure: Restore or stop failure.

        Returns:
            Stable combined failure detail.

        """
        detail: str = f"{type(failure).__name__}: {failure}"
        return detail if current is None else f"{current}; cleanup: {detail}"

    @staticmethod
    def _seconds(*, started: int, finished: int) -> float:
        """Convert a monotonic nanosecond interval to seconds.

        Args:
            started: Inclusive start tick.
            finished: Exclusive finish tick.

        Returns:
            Non-negative elapsed seconds.

        """
        nanoseconds_per_second: int = 1_000_000_000
        return max(0, finished - started) / nanoseconds_per_second

    def _run_target(self, *, target: BenchmarkTarget) -> WorkerBenchmark:
        """Run and clean up one target workflow.

        Args:
            target: Provisioned image workflow.

        Returns:
            Timings, downloaded evidence, and any failure detail.

        """
        machine: MachineRef = MachineRef(
            image=target.image,
            name=target.worker_name,
            backend=target.backend,
        )
        steps: list[StepTiming] = []
        started: int = self._monotonic_ns()
        workflow_finished: int = started
        activated: bool = False
        snapshotted: bool = False
        error: str | None = None
        result_path: Path = self._config.output / f"{target.identifier}.txt"
        result_sha256: str | None = None
        try:
            _ = self._perform(
                machine=machine,
                action=MachineAction.use,
                arguments=None,
                step="start",
                timings=steps,
            )
            activated = True
            _ = self._perform(
                machine=machine,
                action=MachineAction.snapshot,
                arguments={"snapshot": self._config.snapshot, "replace": True},
                step="snapshot",
                timings=steps,
            )
            snapshotted = True
            _ = self._perform(
                machine=machine,
                action=MachineAction.upload,
                arguments={
                    "source": str(object=self._config.payload),
                    "destination": target.remote_script,
                    "recursive": False,
                },
                step="upload",
                timings=steps,
            )
            execution: Json = self._perform(
                machine=machine,
                action=MachineAction.execute,
                arguments={
                    "command": self._command(target=target),
                    "check": True,
                },
                step="execute",
                timings=steps,
            )
            self._validate_execution(data=execution)
            _ = self._perform(
                machine=machine,
                action=MachineAction.download,
                arguments={
                    "source": target.remote_result,
                    "destination": str(object=result_path),
                    "recursive": False,
                },
                step="download",
                timings=steps,
            )
            result_sha256 = self._validate_download(
                target=target,
                path=result_path,
            )
            workflow_finished = self._monotonic_ns()
        except (
            BowmanError,
            ExportError,
            OSError,
            RuntimeError,
            TypeError,
            ValueError,
        ) as failure:
            workflow_finished = self._monotonic_ns()
            error = f"{type(failure).__name__}: {failure}"
        if snapshotted:
            try:
                _ = self._perform(
                    machine=machine,
                    action=MachineAction.restore,
                    arguments={"snapshot": self._config.snapshot},
                    step="restore",
                    timings=steps,
                )
            except (
                BowmanError,
                ExportError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as failure:
                error = self._merge_error(current=error, failure=failure)
        if activated and self._config.stop_workers:
            try:
                _ = self._perform(
                    machine=machine,
                    action=MachineAction.stop,
                    arguments={"remove": False},
                    step="stop",
                    timings=steps,
                )
            except (
                BowmanError,
                ExportError,
                OSError,
                RuntimeError,
                TypeError,
                ValueError,
            ) as failure:
                error = self._merge_error(current=error, failure=failure)
        finished: int = self._monotonic_ns()
        return WorkerBenchmark(
            target=target.identifier,
            worker=target.worker_name,
            success=error is None,
            error=error,
            result_path=result_path if result_sha256 is not None else None,
            result_sha256=result_sha256,
            workflow_seconds=self._seconds(
                started=started,
                finished=workflow_finished,
            ),
            total_seconds=self._seconds(started=started, finished=finished),
            steps=tuple(steps),
        )

    def _perform(
        self,
        *,
        machine: MachineRef,
        action: MachineAction,
        arguments: URIValues | None,
        step: str,
        timings: list[StepTiming],
    ) -> Json:
        """Execute and time one signed action.

        Args:
            machine: Saved image and worker identity.
            action: Lifecycle operation.
            arguments: Action operands.
            step: Stable report step name.
            timings: Owned timing accumulator.

        Returns:
            Serializable action result.

        """
        started: int = self._monotonic_ns()
        result: Json = self._gateway.perform(
            machine=machine,
            action=action,
            arguments=arguments,
        )
        finished: int = self._monotonic_ns()
        timings.append(
            StepTiming(
                name=step,
                seconds=self._seconds(started=started, finished=finished),
            ),
        )
        return result

    def _write_report(self, *, report: BenchmarkReport) -> None:
        """Atomically persist current benchmark progress.

        Args:
            report: Current completed target results.

        """
        destination: Path = self._config.output / "benchmark.json"
        temporary: Path = destination.with_suffix(suffix=".json.partial")
        temporary.write_text(
            data=dumps(obj=report.to_json(), indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        _ = temporary.replace(target=destination)


def _parser() -> ArgumentParser:
    """Create the benchmark command parser.

    Returns:
        Configured argument parser.

    """
    parser: ArgumentParser = ArgumentParser(
        description=(
            "Start, snapshot, exercise, download from, restore, and stop "
            "provisioned Conjure QEMU and Docker workers."
        ),
    )
    parser.add_argument("--images", type=Path, default=Constants.images)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--snapshot", default="benchmark-clean")
    parser.add_argument(
        "--target",
        action="append",
        choices=tuple(target.identifier for target in TARGETS),
        help="Benchmark only this target; repeat for multiple targets.",
    )
    parser.add_argument(
        "--keep-running",
        action="store_true",
        help="Leave restored workers running after the benchmark.",
    )
    return parser


def select_targets(*, values: list[str] | None) -> tuple[BenchmarkTarget, ...]:
    """Resolve CLI target filters in canonical order.

    Args:
        values: Optional repeated target identifiers.

    Returns:
        All targets or the selected canonical subset.

    """
    if values is None:
        return TARGETS
    selected: frozenset[str] = frozenset(values)
    return tuple(target for target in TARGETS if target.identifier in selected)


def _default_output(*, now: datetime) -> Path:
    """Create a collision-resistant human-readable run directory path.

    Args:
        now: UTC run timestamp.

    Returns:
        Default host output directory.

    """
    return Constants.output_root / now.strftime(format="%Y%m%dT%H%M%S.%fZ")


def _utc_now() -> datetime:
    """Return the current UTC time for the command composition root.

    Returns:
        Current timezone-aware UTC timestamp.

    """
    return datetime.now(tz=UTC)


def main(arguments: list[str] | None = None) -> int:
    """Run provisioned worker benchmarks from the command line.

    Args:
        arguments: Command arguments excluding the executable name.

    Returns:
        Zero when every workflow and cleanup step succeeds, otherwise one.

    """
    parsed: Namespace = _parser().parse_args(args=arguments)
    now: datetime = datetime.now(tz=UTC)
    output: Path = (
        parsed.output.expanduser().resolve()
        if parsed.output is not None
        else _default_output(now=now)
    )
    manager: ConjureBowman = ConjureBowman(
        images=parsed.images,
        key=token_bytes(nbytes=32),
        audience="provisioned-worker-benchmark",
    )
    runner: BenchmarkRunner = BenchmarkRunner(
        config=BenchmarkConfig(
            images=parsed.images.expanduser().resolve(),
            output=output,
            payload=Constants.payload,
            snapshot=parsed.snapshot,
            stop_workers=not parsed.keep_running,
            targets=select_targets(values=parsed.target),
        ),
        gateway=BowmanGateway(manager=manager),
        monotonic_clock=monotonic_ns,
        wall_clock=_utc_now,
    )
    report: BenchmarkReport = runner.run()
    _ = stdout.write(dumps(obj=report.to_json(), indent=2) + "\n")
    return 0 if report.success else 1


if __name__ == "__main__":
    raise SystemExit(main())
