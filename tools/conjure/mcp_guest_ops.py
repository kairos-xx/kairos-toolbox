"""Share broker-controlled guest operations across Docker and VM workers."""

from __future__ import annotations

from base64 import b64encode
from dataclasses import dataclass
from json import JSONDecodeError, loads
from pathlib import Path
from re import fullmatch
from secrets import token_hex
from tempfile import TemporaryDirectory
from textwrap import dedent
from typing import TYPE_CHECKING, Final, Protocol, cast, final

from mcp_shipyard.broker import WheelArtifact, snapshot
from mcp_shipyard.environments import EnvironmentPolicyError

from .mcp_guest import Programs, payload

if TYPE_CHECKING:
    from mcp_shipyard.environments import (
        EnvironmentCommandResult,
        EnvironmentProfile,
        ResourcePolicy,
    )
    from mcp_shipyard.models import JsonObject, JsonValue


class GuestRun(Protocol):
    """Execute argv under the selected guest identity and policy."""

    def __call__(
        self,
        *,
        argv: tuple[str, ...],
        timeout_seconds: float,
    ) -> EnvironmentCommandResult:
        """Execute a bounded guest command.

        Args:
            argv: Exact guest argument vector.
            timeout_seconds: Command deadline.

        Returns:
            Real guest command result.

        """
        ...


class GuestStage(Protocol):
    """Transfer an approved artifact without requiring guest networking."""

    def __call__(self, *, source: Path, destination: str) -> None:
        """Copy one approved host artifact into the disposable guest.

        Args:
            source: Operator-selected local artifact.
            destination: Broker-generated guest path.

        """
        ...


@final
class Constants:
    """Bound optional guest operations.

    Attributes:
        bytes_limit: Maximum resource request/response bytes.
        media_limit: Maximum media type length.
        max_port: Highest guest TCP service port.
        max_wheels: Maximum artifacts in one managed installation.
        methods: HTTP verbs accepted by the loopback relay.
        mkdir: Fixed guest directory creation source.

    """

    bytes_limit: Final[int] = 512 * 1024
    media_limit: Final[int] = 256
    max_port: Final[int] = 65535
    max_wheels: Final[int] = 64
    methods: Final[frozenset[str]] = frozenset(
        {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"},
    )
    mkdir: Final[str] = dedent(
        text="""
        from pathlib import Path;
        from sys import argv;
        Path(argv[1]).mkdir(mode=0o700,parents=True,exist_ok=True)
        """,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class GuestLayout:
    """Describe guest paths independently of the host operating system.

    Attributes:
        workspace: Private writable guest workspace.
        python: Provisioned guest Python executable.
        shell_archive: Operator-provided optional shell artifact.
        pip_seed: Optional integrity-pinned installer for offline guest venvs.

    """

    workspace: str
    python: str
    shell_archive: Path | None = None
    pip_seed: WheelArtifact | None = None


class GuestOperations:
    """Stage artifacts and enforce grants independently of applications."""

    def __init__(
        self,
        *,
        execute: GuestRun,
        stage: GuestStage,
        profile: EnvironmentProfile,
        layout: GuestLayout,
    ) -> None:
        """Bind only one disposable guest's approved policy and transport.

        Args:
            execute: Guest argv runner with enforced identity and deadlines.
            stage: Controlled file transfer, independent of guest networking.
            profile: Frozen operator policy.
            layout: Guest paths and optional independent shell artifact.

        """
        self._execute: GuestRun = execute
        self._stage: GuestStage = stage
        self._profile: EnvironmentProfile = profile
        self._workspace: str = layout.workspace
        self._python: str = layout.python
        self._shell_archive: Path | None = layout.shell_archive
        self._pip_seed: WheelArtifact | None = layout.pip_seed

    def install_shell(self) -> None:
        """Stage the independent District-lite artifact without curl or egress.

        Raises:
            EnvironmentPolicyError: When the profile did not grant a shell.

        """
        if not self._profile.district_shell or self._shell_archive is None:
            msg: str = "This profile does not grant an interactive shell"
            raise EnvironmentPolicyError(msg)
        directory: str = f"{self._workspace}/.mcp"
        self._mkdir(directory=directory)
        self._stage(
            source=self._shell_archive,
            destination=f"{directory}/district-lite.pyz",
        )

    def install_packages(
        self,
        *,
        wheels: tuple[Path, ...],
        system: bool,
    ) -> EnvironmentCommandResult:
        """Install approved wheels without an index or dependency fetch.

        Args:
            wheels: Broker-approved integrity-verified wheel artifacts.
            system: Install into the guest system rather than a private venv.

        Returns:
            Actual bounded pip exit status and output.

        Raises:
            EnvironmentPolicyError: When the explicit grant or artifacts fail.

        """
        policy: ResourcePolicy = self._profile.policy
        if policy.packages == "disabled" or (
            system and (policy.packages != "system" or not policy.elevation)
        ):
            msg: str = "Package installation is not granted by this profile"
            raise EnvironmentPolicyError(msg)
        if (
            not wheels
            or len(wheels) > Constants.max_wheels
            or any(
                not wheel.is_file()
                or wheel.is_symlink()
                or fullmatch(
                    pattern=r"[A-Za-z0-9_.+!-]+\.whl",
                    string=wheel.name,
                )
                is None
                for wheel in wheels
            )
        ):
            msg = "Managed installation requires approved wheel files"
            raise EnvironmentPolicyError(msg)
        directory: str = (
            f"{self._workspace}/.mcp/wheels-{token_hex(nbytes=12)}"
        )
        self._mkdir(directory=directory)
        destinations: list[JsonValue] = []
        for wheel in wheels:
            target: str = f"{directory}/{wheel.name}"
            self._stage(source=wheel, destination=target)
            destinations.append(target)
        seed: str = self._stage_seed(directory=directory)
        return self._execute(
            argv=(
                self._python,
                "-c",
                Programs.install,
                payload(
                    value={
                        "workspace": self._workspace,
                        "wheels": destinations,
                        "system": system,
                        "pip_seed": seed,
                    },
                ),
            ),
            timeout_seconds=self._profile.policy.timeout_seconds,
        )

    def request_resource(
        self,
        *,
        port: int,
        method: str,
        path: str,
        body: bytes,
        content_type: str,
    ) -> JsonObject:
        """Relay bounded HTTP to an approved guest loopback service.

        Args:
            port: Operator-allowlisted guest service port.
            method: Explicit HTTP method.
            path: Relative request target without control characters.
            body: Bounded request body.
            content_type: Single media type header.

        Returns:
            Guest service status, media type and bounded base64 body.

        Raises:
            EnvironmentPolicyError: When exposure or a request is invalid.

        """
        if (
            not self._profile.policy.expose_resources
            or isinstance(port, bool)
            or not 0 < port <= Constants.max_port
            or method not in Constants.methods
            or not path.startswith("/")
            or path.startswith("//")
            or any(
                character in path + content_type for character in "\r\n\x00"
            )
            or len(body) > Constants.bytes_limit
            or len(content_type) > Constants.media_limit
        ):
            msg: str = "Resource exposure or request is not granted"
            raise EnvironmentPolicyError(msg)
        result: EnvironmentCommandResult = self._execute(
            argv=(
                self._python,
                "-c",
                Programs.relay,
                payload(
                    value={
                        "port": port,
                        "method": method,
                        "path": path,
                        "body": b64encode(s=body).decode(),
                        "content_type": content_type,
                    },
                ),
            ),
            timeout_seconds=self._profile.policy.timeout_seconds,
        )
        if result.exit_code:
            msg = "Guest resource request failed"
            raise EnvironmentPolicyError(msg)
        try:
            decoded: JsonValue = cast(
                typ="JsonValue",
                val=loads(s=result.stdout),
            )
        except JSONDecodeError as error:
            msg = "Guest resource returned an invalid response"
            raise EnvironmentPolicyError(msg) from error
        if not isinstance(decoded, dict):
            msg = "Guest resource returned an invalid response"
            raise EnvironmentPolicyError(msg)
        return decoded

    def _stage_seed(self, *, directory: str) -> str:
        """Stage an integrity-pinned offline pip seed when configured.

        Args:
            directory: Private guest artifact staging directory.

        Returns:
            Guest seed-wheel path, or empty for a template with ensurepip.

        """
        if self._pip_seed is None:
            return ""
        with TemporaryDirectory(prefix="shipyard-pip-") as scratch:
            source: Path = Path(scratch) / self._pip_seed.path.name
            snapshot(artifact=self._pip_seed, destination=source)
            destination: str = f"{directory}/{source.name}"
            self._stage(source=source, destination=destination)
        return destination

    def _mkdir(self, *, directory: str) -> None:
        """Create broker-owned staging paths without shell interpolation.

        Args:
            directory: Broker-generated guest path.

        Raises:
            EnvironmentPolicyError: When the guest cannot stage artifacts.

        """
        result: EnvironmentCommandResult = self._execute(
            argv=(self._python, "-c", Constants.mkdir, directory),
            timeout_seconds=self._profile.policy.timeout_seconds,
        )
        if result.exit_code:
            msg: str = "Guest artifact staging failed"
            raise EnvironmentPolicyError(msg)


def stage_file(
    *,
    execute: GuestRun,
    layout: GuestLayout,
    source: Path,
    destination: str,
) -> None:
    """Write a local artifact as the guest identity through bounded argv.

    Args:
        execute: Deadline-bound guest runner.
        layout: Approved guest workspace and executable.
        source: Broker-approved regular artifact.
        destination: Broker-generated guest path.

    Raises:
        EnvironmentPolicyError: When staging escapes its workspace or fails.

    """
    if not destination.startswith(layout.workspace + "/") or (
        ".." in destination.replace("\\", "/").split(sep="/")
        or source.is_symlink()
        or not source.is_file()
    ):
        msg: str = "Invalid guest staging path"
        raise EnvironmentPolicyError(msg)
    first: bool = True
    with source.open(mode="rb") as stream:
        while True:
            chunk: bytes = stream.read(16384)
            result: EnvironmentCommandResult = execute(
                argv=(
                    layout.python,
                    "-c",
                    Programs.stage,
                    destination,
                    "0" if first else "1",
                    b64encode(s=chunk).decode(),
                ),
                timeout_seconds=30,
            )
            if result.exit_code:
                msg = "Guest artifact transfer failed"
                raise EnvironmentPolicyError(msg)
            first = False
            if not chunk:
                break
