"""Provide hardened disposable Docker workers to the generic MCP pipeline."""

from __future__ import annotations

from json import loads
from pathlib import Path
from re import fullmatch
from typing import TYPE_CHECKING, cast

from mcp_shipyard.environments import (
    EnvironmentCommandResult,
    EnvironmentPolicyError,
    RuntimeCapabilities,
)
from mcp_shipyard.leases import fingerprint

from tools.conjure.bounded_output import capture
from tools.conjure.config import DockerConfig
from tools.conjure.docker import DockerRunner
from tools.conjure.job_sandbox import Constants as SandboxConstants
from tools.conjure.job_security import validate_image
from tools.conjure.mcp_guest import Programs
from tools.conjure.mcp_guest_ops import (
    GuestLayout,
    GuestOperations,
    stage_file,
)
from tools.conjure.mcp_terminal import ProcessTerminal

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mcp_shipyard.environments import EnvironmentProfile
    from mcp_shipyard.models import JsonObject, JsonValue

    from tools.conjure.models import CommandResult


class DockerEnvironment:
    """Own one hardened disposable Conjure runner."""

    def __init__(
        self,
        *,
        runner: DockerRunner,
        profile: EnvironmentProfile,
        terminal_argv: tuple[str, ...],
        shell_archive: Path | None = None,
    ) -> None:
        """Take ownership of a runner whose close destroys the container.

        Args:
            runner: Newly created owning runner.
            profile: Frozen operator-approved policy.
            terminal_argv: Trusted control command for this container.
            shell_archive: Optional operator-provided shell artifact.

        """
        self._runner: DockerRunner = runner
        self._profile: EnvironmentProfile = profile
        self._terminal_argv: tuple[str, ...] = terminal_argv
        self._terminals: list[ProcessTerminal] = []
        self._operations: GuestOperations = GuestOperations(
            execute=self.run,
            stage=self.stage,
            profile=profile,
            layout=GuestLayout(
                workspace="/workspace",
                python="python3",
                shell_archive=shell_archive,
            ),
        )

    def run(
        self,
        *,
        argv: tuple[str, ...],
        timeout_seconds: float,
    ) -> EnvironmentCommandResult:
        """Execute argv without implicit shell interpolation.

        Args:
            argv: Guest command vector.
            timeout_seconds: Enforced command deadline.

        Returns:
            Real exit status and command output.

        """
        result: CommandResult = self._runner.run(
            command=argv,
            timeout_seconds=timeout_seconds,
            output_limit_bytes=1024 * 1024,
        )
        return EnvironmentCommandResult(
            exit_code=result.return_code,
            stdout=result.stdout,
            stderr=result.stderr,
        )

    def install_shell(self) -> None:
        """Stage the operator's shell artifact within this environment."""
        self._operations.install_shell()

    def stage(self, *, source: Path, destination: str) -> None:
        """Stage without root-owned Docker copy artifacts.

        Args:
            source: Broker-approved artifact.
            destination: Broker-generated workspace path.

        """
        stage_file(
            execute=self.run,
            layout=GuestLayout(workspace="/workspace", python="python3"),
            source=source,
            destination=destination,
        )

    def open_terminal(self) -> ProcessTerminal:
        """Open a guest PTY under the container's configured identity.

        Returns:
            Owned terminal control stream.

        Raises:
            EnvironmentPolicyError: When shell access was not granted.

        """
        if not self._profile.district_shell:
            msg: str = "Interactive shell access is not granted"
            raise EnvironmentPolicyError(msg)
        channel: ProcessTerminal = ProcessTerminal(argv=self._terminal_argv)
        self._terminals.append(channel)
        return channel

    def install_packages(
        self,
        *,
        wheels: tuple[Path, ...],
        system: bool,
    ) -> EnvironmentCommandResult:
        """Install approved wheels under the configured package grant.

        Args:
            wheels: Broker-verified local artifacts.
            system: Whether installation targets guest system Python.

        Returns:
            Actual bounded pip result.

        """
        return self._operations.install_packages(wheels=wheels, system=system)

    def request_resource(
        self,
        *,
        port: int,
        method: str,
        path: str,
        body: bytes,
        content_type: str,
    ) -> JsonObject:
        """Relay an authenticated request without publishing a host port.

        Args:
            port: Broker-approved guest loopback port.
            method: HTTP method.
            path: Relative request target.
            body: Bounded request bytes.
            content_type: Validated media type.

        Returns:
            Bounded guest HTTP response.

        """
        return self._operations.request_resource(
            port=port,
            method=method,
            path=path,
            body=body,
            content_type=content_type,
        )

    def close(self) -> None:
        """Stop and remove only this runner's disposable container."""
        self._runner.close()
        for channel in self._terminals:
            channel.close()
        self._terminals.clear()


class DockerEnvironmentProvider:
    """Create workers only from operator-approved, digest-pinned images."""

    def __init__(
        self,
        *,
        templates: Mapping[str, str],
        executable: Path = Path("docker"),
        shell_archive: Path | None = None,
    ) -> None:
        """Freeze the approved image catalog.

        Args:
            templates: Template identifiers mapped to pinned images.
            executable: Operator-selected Docker executable.
            shell_archive: Independently built District-lite artifact.

        """
        self._templates: dict[str, str] = dict(templates)
        self._executable: Path = executable
        self._shell_archive: Path | None = shell_archive

    @property
    def capabilities(self) -> RuntimeCapabilities:
        """Describe policies the container configuration actually enforces.

        Returns:
            Linux container capabilities, with no guessed VM permissions.

        """
        return RuntimeCapabilities(
            isolated=True,
            platforms=frozenset({"linux"}),
            network_modes=frozenset({"none", "internet"}),
            elevation_modes=frozenset({False, True}),
            package_modes=frozenset({"disabled", "environment", "system"}),
            exposure_modes=frozenset({False, True}),
            supports_district_shell=self._shell_archive is not None,
        )

    def create(
        self,
        *,
        name: str,
        profile: EnvironmentProfile,
    ) -> DockerEnvironment:
        """Validate policy and create one disposable isolation boundary.

        Args:
            name: Host-generated worker identifier.
            profile: Operator-approved template and security policy.

        Returns:
            Started worker with explicit destruction ownership.

        Raises:
            EnvironmentPolicyError: When the template is not approved.
            BaseExceptionGroup: When both creation and cleanup fail.

        """
        self.capabilities.require(profile=profile)
        validate_name(name=name)
        image: str | None = self._templates.get(profile.template)
        if image is None:
            msg: str = "Disposable image template is not registered"
            raise EnvironmentPolicyError(msg)
        validate_image(image=image, required=True)
        runner: DockerRunner = DockerRunner(
            config=DockerConfig(
                image=image,
                docker_executable=self._executable,
                create_arguments=(
                    "--name",
                    name,
                    "--label",
                    f"mcp.shipyard.owner={name}",
                    "--label",
                    f"mcp.shipyard.profile={fingerprint(profile=profile)}",
                    "--user",
                    "0:0" if profile.policy.elevation else "65534:65534",
                    "--network",
                    "none" if profile.policy.network == "none" else "bridge",
                    "--cap-drop",
                    "ALL",
                    "--security-opt",
                    "no-new-privileges",
                    *(
                        ()
                        if profile.policy.packages == "system"
                        and profile.policy.elevation
                        else ("--read-only",)
                    ),
                    "--cpus",
                    "1",
                    "--memory",
                    "512m",
                    "--memory-swap",
                    "512m",
                    "--pids-limit",
                    "128",
                    "--tmpfs",
                    "/workspace:rw,nosuid,size=64m,mode=1777",
                    "--tmpfs",
                    f"{SandboxConstants.scratch}:rw,noexec,nosuid,"
                    "size=64m,mode=1777",
                ),
                command=("tail", "-f", "/dev/null"),
                working_directory="/workspace",
                remove_on_close=True,
                stop_timeout_seconds=1,
            ),
        )
        try:
            runner.start()
        except BaseException as primary:
            try:
                runner.close()
            except (OSError, RuntimeError, ValueError) as cleanup:
                msg = "Environment creation and cleanup failed"
                raise BaseExceptionGroup(msg, [primary, cleanup]) from None
            raise
        return self._environment(runner=runner, name=name, profile=profile)

    def attach(
        self,
        *,
        name: str,
        profile: EnvironmentProfile,
    ) -> DockerEnvironment:
        """Recover only a worker bound to the unchanged approved policy.

        Args:
            name: Persisted host-generated identifier.
            profile: Unchanged operator configuration.

        Returns:
            Owning handle to the verified container.

        Raises:
            EnvironmentPolicyError: When ownership or policy differs.

        """
        self.capabilities.require(profile=profile)
        labels: JsonObject | None = self._labels(name=name)
        if labels is None or labels.get("mcp.shipyard.profile") != (
            fingerprint(profile=profile)
        ):
            msg: str = "Container is unavailable or its policy changed"
            raise EnvironmentPolicyError(msg)
        runner: DockerRunner = DockerRunner(
            config=DockerConfig(
                image=self._templates[profile.template],
                docker_executable=self._executable,
                working_directory="/workspace",
                remove_on_close=True,
                stop_timeout_seconds=1,
            ),
            container_id=name,
            owns_container=True,
        )
        return self._environment(runner=runner, name=name, profile=profile)

    def destroy(self, *, name: str) -> None:
        """Remove an owned worker, refusing arbitrary container adoption.

        Args:
            name: Host-generated worker identifier.

        Raises:
            RuntimeError: When Docker cannot confirm removal.

        """
        if self._labels(name=name) is None:
            return
        result: CommandResult = capture(
            argv=(str(object=self._executable), "rm", "--force", name),
            timeout_seconds=15,
            max_bytes=65536,
        )
        if result.return_code:
            msg: str = "Owned container removal failed"
            raise RuntimeError(msg)

    def _environment(
        self,
        *,
        runner: DockerRunner,
        name: str,
        profile: EnvironmentProfile,
    ) -> DockerEnvironment:
        """Bind optional guest operations to this container only.

        Args:
            runner: Owning container runner.
            name: Verified worker name.
            profile: Frozen policy.

        Returns:
            Shared pipeline worker with optional operations.

        """
        return DockerEnvironment(
            runner=runner,
            profile=profile,
            shell_archive=self._shell_archive,
            terminal_argv=(
                str(object=self._executable),
                "exec",
                "-i",
                name,
                "python3",
                "-c",
                Programs.terminal,
            ),
        )

    def _labels(self, *, name: str) -> JsonObject | None:
        """Check the ownership label without accepting daemon failures.

        Args:
            name: Exact generated worker identifier.

        Returns:
            Ownership labels, or None for a confirmed absent container.

        Raises:
            EnvironmentPolicyError: When a container is not owned.
            RuntimeError: When inspection cannot establish ownership.

        """
        validate_name(name=name)
        result: CommandResult = capture(
            argv=(
                str(object=self._executable),
                "container",
                "inspect",
                name,
                "--format",
                "{{json .Config.Labels}}",
            ),
            timeout_seconds=15,
            max_bytes=65536,
        )
        if result.return_code:
            if "No such container" in result.stdout or (
                "No such object" in result.stdout
            ):
                return None
            msg: str = "Cannot establish Docker worker ownership"
            raise RuntimeError(msg)
        labels: JsonValue = cast(typ="JsonValue", val=loads(s=result.stdout))
        if not isinstance(labels, dict) or (
            labels.get("mcp.shipyard.owner") != name
        ):
            msg = "Refusing an unowned Docker worker"
            raise EnvironmentPolicyError(msg)
        return labels


def validate_name(*, name: str) -> None:
    """Reject worker identifiers outside the persistent lease namespace.

    Args:
        name: Proposed worker identifier.

    Raises:
        EnvironmentPolicyError: When the identifier is not host-generated.

    """
    if fullmatch(pattern=r"mcp-[0-9a-f]{24}", string=name) is None:
        msg: str = "Invalid disposable worker identifier"
        raise EnvironmentPolicyError(msg)
